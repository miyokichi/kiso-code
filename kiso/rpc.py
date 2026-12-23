"""Minimal synchronous JSON-RPC with stdio, LSP and MCP HTTP framing."""

from __future__ import annotations

import collections
import contextlib
import json
import queue
import subprocess
import threading
import time
import urllib.error
import urllib.request

from .config import validate_endpoint
from .jobs import terminate
from .mcp_auth import NeedsLogin
from .providers.http import event_lines, urlopen
from .util import KisoError, dumps

LIMIT = 16_000_000


class RPCError(KisoError):
    def __init__(self, message, code=None):
        self.code = code
        super().__init__(message)


class RPC:
    def __init__(self, timeout=30, handler=None):
        self.lock = threading.RLock()
        self.timeout = timeout
        self.handler = handler
        self.next_id = 0
        self.queue = queue.Queue(maxsize=512)
        self.notices = collections.deque(maxlen=250)
        self.closed = False

    def receive(self, data):
        if not isinstance(data, dict):
            raise RPCError("Invalid RPC payload")
        if "method" in data:
            if "id" not in data:
                self.notices.append(data)
                return
            response = {"jsonrpc": "2.0", "id": data["id"]}
            if data["method"] == "ping":
                response["result"] = {}
            elif self.handler:
                try:
                    response["result"] = self.handler(data["method"], data.get("params", {}))
                except Exception as e:  # noqa: BLE001 - Convert handler errors to JSON-RPC errors.
                    response["error"] = {"code": -32603, "message": str(e)}
            else:
                response["error"] = {"code": -32601, "message": "Unsupported client method"}
            self.send(response)
        else:
            self.queue.put_nowait(data)

    def notify(self, method, params=None):
        with self.lock:
            if self.closed:
                raise RPCError("RPC closed")
            self.send(
                {
                    "jsonrpc": "2.0",
                    "method": method,
                    **({"params": params} if params is not None else {}),
                }
            )

    def request(self, method, params=None):
        with self.lock:
            if self.closed:
                raise RPCError("RPC closed")
            self.next_id += 1
            rid = self.next_id
            end = time.monotonic() + self.timeout
            self.send(
                {
                    "jsonrpc": "2.0",
                    "id": rid,
                    "method": method,
                    **({"params": params} if params is not None else {}),
                }
            )
            while True:
                try:
                    obj = self.queue.get(timeout=max(0, end - time.monotonic()))
                except queue.Empty as e:
                    raise RPCError(f"{method} timed out") from e
                if isinstance(obj, Exception):
                    raise RPCError(f"{method}: {obj}") from obj
                if obj.get("id") != rid:
                    continue
                if err := obj.get("error"):
                    raise RPCError(str(err.get("message", "RPC error")), err.get("code"))
                return obj.get("result")

    def close(self):
        self.closed = True


class HostRPC(RPC):
    """Carry MCP JSON-RPC frames over a bidirectional SDK control channel."""

    def __init__(self, name, exchange, timeout, handler):
        super().__init__(timeout, handler)
        self.name = name
        self.exchange = exchange

    def send(self, obj):
        answer = self.exchange(
            {"subtype": "mcp_message", "server_name": self.name, "message": obj}, self.timeout
        )
        if "id" in obj:
            reply = answer.get("mcp_response")
            if not isinstance(reply, dict) or reply.get("id") != obj["id"]:
                raise RPCError("Mismatched SDK MCP reply")
            self.receive(reply)


class Stdio(RPC):
    def __init__(self, argv, cwd, env, timeout=30, handler=None, *, framed=False):
        super().__init__(timeout, handler)
        self.framed = framed
        self.write_lock = threading.Lock()
        self.errors = ""
        self.proc = subprocess.Popen(
            argv,
            cwd=cwd,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        self.readers = [
            threading.Thread(target=fn, daemon=True) for fn in (self._read, self._stderr)
        ]
        for th in self.readers:
            th.start()

    def _stderr(self):
        while chunk := self.proc.stderr.read1(4096):
            self.errors = (self.errors + chunk.decode(errors="replace"))[-3000:]

    def _read(self):
        f = self.proc.stdout
        try:
            while not self.closed:
                if self.framed:
                    length = None
                    while True:
                        header = f.readline(4096)
                        if not header:
                            raise EOFError("Language server disconnected")
                        if not header.strip():
                            break
                        key, _, value = header.partition(b":")
                        if key.lower() == b"content-length":
                            length = int(value.strip())
                    if length is None or not 0 < length <= LIMIT:
                        raise RPCError("Invalid Content-Length")
                    raw = f.read(length)
                else:
                    raw = f.readline(LIMIT + 1)
                if not raw or len(raw) > LIMIT:
                    raise RPCError("Server disconnected or message too large")
                if not raw.strip():
                    continue
                self.receive(json.loads(raw))
        except Exception as exc:  # noqa: BLE001 - Wake the caller on any reader failure.
            with contextlib.suppress(queue.Full):
                self.queue.put_nowait(exc)

    def send(self, obj):
        raw = dumps(obj).encode()
        data = (
            (f"Content-Length: {len(raw)}\r\n\r\n".encode() + raw) if self.framed else raw + b"\n"
        )
        with self.write_lock:
            try:
                self.proc.stdin.write(data)
                self.proc.stdin.flush()
            except (OSError, ValueError) as e:
                raise RPCError("RPC process closed its input") from e

    def close(self):
        if self.closed:
            return
        super().close()
        with contextlib.suppress(OSError):
            self.proc.stdin.close()
        try:
            self.proc.wait(timeout=0.3)
        except subprocess.TimeoutExpired:
            terminate(self.proc)
            try:
                self.proc.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                terminate(self.proc, force=True)
                self.proc.wait()
        for thread in self.readers:
            thread.join(timeout=0.5)
        for f in (self.proc.stdout, self.proc.stderr):
            f.close()


class StreamHTTP(RPC):
    def __init__(self, url, headers, timeout=30, handler=None, *, auth=None):
        super().__init__(timeout, handler)
        validate_endpoint(url.split("?")[0])
        self.url = url
        self.headers = {"Accept": "application/json, text/event-stream", **headers}
        self.session = None
        self.protocol = None
        self.auth = auth

    def _open(self, req):
        token = self.auth.bearer() if self.auth else None
        for attempt in range(2):
            if token:
                req.add_unredirected_header("Authorization", "Bearer " + token)
            try:
                return urlopen(req, self.timeout)
            except urllib.error.HTTPError as e:
                e.close()
                # Retry only an explicit rejection before authentication.
                if e.code == 401 and not attempt and token and self.auth:
                    token = self.auth.bearer(rejected=token)
                    if token:
                        continue
                if e.code in (401, 403) and self.auth:
                    raise NeedsLogin(
                        f"MCP HTTP {e.code}. Check scopes and run kiso mcp login {self.auth.name}"
                    ) from None
                raise RPCError(f"MCP HTTP {e.code}", e.code) from e

    def send(self, obj):
        headers = {"Content-Type": "application/json", **self.headers}
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        if self.protocol:
            headers["MCP-Protocol-Version"] = self.protocol
        req = urllib.request.Request(self.url, dumps(obj).encode(), headers)
        with self._open(req) as fp:
            if fp.headers.get("Mcp-Session-Id"):
                self.session = fp.headers["Mcp-Session-Id"]
            if fp.status in (202, 204):
                return
            if "text/event-stream" in fp.headers.get("Content-Type", "").lower():
                for _, raw in event_lines(fp):
                    msg = json.loads(raw)
                    self.receive(msg)
                    if "method" not in msg and msg.get("id") == obj.get("id"):
                        break
            else:
                raw = fp.read(LIMIT + 1)
                if len(raw) > LIMIT:
                    raise RPCError("RPC response too large")
                if raw.strip():
                    self.receive(json.loads(raw))

    def close(self):
        super().close()
        if self.session:
            headers = {**self.headers, "Mcp-Session-Id": self.session}
            if self.protocol:
                headers["MCP-Protocol-Version"] = self.protocol
            with contextlib.suppress(OSError, KisoError):
                self._open(
                    urllib.request.Request(self.url, headers=headers, method="DELETE")
                ).close()
            self.session = None


class EventStream(StreamHTTP):
    """Legacy two-connection MCP SSE. Never forward headers to another origin."""

    def __init__(self, url, headers, timeout=30, handler=None, *, auth=None):
        import urllib.parse

        super().__init__(url, headers, timeout, handler, auth=auth)
        self.endpoint = None
        self.failure = None
        self.ready = threading.Event()
        req = urllib.request.Request(url, headers={**self.headers, "Accept": "text/event-stream"})
        self.fp = self._open(req)

        def read():
            try:
                for name, body in event_lines(self.fp):
                    if self.closed:
                        return
                    if name == "endpoint":
                        endpoint = urllib.parse.urljoin(self.url, body.strip())
                        current = urllib.parse.urlsplit(self.url)
                        target = urllib.parse.urlsplit(endpoint)
                        if (target.scheme, target.netloc) != (
                            current.scheme,
                            current.netloc,
                        ) or target.fragment:
                            raise RPCError("MCP SSE changed the endpoint origin")
                        self.endpoint = endpoint
                        self.ready.set()
                    elif name in ("message", ""):
                        self.receive(json.loads(body))
                if not self.closed:
                    raise RPCError("MCP event stream ended")
            except Exception as e:  # noqa: BLE001 - Propagate failures to the SSE consumer.
                self.failure = e
                self.ready.set()
                with contextlib.suppress(queue.Full):
                    self.queue.put_nowait(e)

        self.thread = threading.Thread(target=read, daemon=True)
        self.thread.start()
        if not self.ready.wait(self.timeout) or not self.endpoint:
            self.close()
            raise RPCError(str(self.failure or "MCP SSE endpoint not received"))

    def send(self, obj):
        if self.failure:
            raise RPCError(f"MCP event stream failed: {self.failure}")
        headers = {**self.headers, "Content-Type": "application/json"}
        req = urllib.request.Request(self.endpoint, dumps(obj).encode(), headers)
        with self._open(req) as fp:
            if fp.status not in (200, 202, 204):
                raise RPCError(f"SSE POST failed: {fp.status}")

    def close(self):
        if self.closed:
            return
        self.closed = True
        import socket

        with contextlib.suppress(OSError, AttributeError):
            self.fp.fp.raw._sock.shutdown(socket.SHUT_RDWR)
        self.thread.join(timeout=0.5)
        self.fp.close()
