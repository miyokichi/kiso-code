"""HTTP, SSE and newline-delimited JSON transport, with bounded retries."""

from __future__ import annotations

import json
import math
import random
import time
import urllib.error
import urllib.request
from collections.abc import Iterator

from .. import __version__
from ..config import Route, loopback_url
from ..types import Call, Reply
from ..util import Cancelled, KisoError, clip, dumps, redact, terminal


class ProviderError(KisoError):
    def __init__(self, message, *, status=0, transient=False, retry_after=0.0):
        super().__init__(message)
        self.status = status
        self.transient = transient
        self.retry_after = retry_after

    @property
    def can_fallback(self):
        return self.transient or self.status in (404, 410)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Do not forward authorization or other secrets to redirect targets."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def authorized(route, send, cancelled=None):
    """Resolve a helper only for an actual request. Refresh once after an HTTP auth error."""
    helper = route.key_helper

    def prepare(value):
        if route.aws_region:
            return route.change(aws_credentials=value)
        return route.change(key=value)

    value, generation = helper.read(route, cancelled=cancelled)
    try:
        return send(prepare(value))
    except ProviderError as exc:
        if exc.status not in (401, 403):
            raise
    value, _ = helper.read(route, cancelled=cancelled, rejected=generation)
    return send(prepare(value))


def urlopen(req, timeout):
    url = req if isinstance(req, str) else req.full_url
    if loopback_url(url):
        # In particular, do not send prompts or keys to a system HTTP_PROXY
        # when NO_PROXY is unset, incomplete, or unsupported on this platform.
        return urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect()).open(
            req, timeout=timeout
        )
    return urllib.request.build_opener(NoRedirect()).open(req, timeout=timeout)


def event_lines(fp, *, limit=16_000_000):
    """Read SSE records, including comments, multi-line data and a missing last blank."""
    name, data, size = "", [], 0
    while True:
        raw = fp.readline(limit + 1)
        if not raw or raw in (b"\n", b"\r\n", b"\r"):
            if data:
                yield name, "\n".join(data)
            if not raw:
                return
            name, data, size = "", [], 0
            continue
        size += len(raw)
        if size > limit:
            raise ProviderError("Event size limit exceeded")
        line = raw.decode("utf-8-sig").rstrip("\r\n")
        field, _, body = line.partition(":")
        body = body.removeprefix(" ")
        if field == "event":
            name = body
        elif field == "data":
            data.append(body)


def wire_decoder():
    """Reject ambiguous fields and non-finite numbers before tool dispatch."""

    def unique(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError("Duplicate JSON key")
        return data

    def finite(value):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("Non-finite JSON number")
        return number

    return json.JSONDecoder(object_pairs_hook=unique, parse_float=finite, parse_constant=finite)


def parse_object(value):
    try:
        if isinstance(value, bytes):
            value = value.decode("utf-8-sig")
        obj = wire_decoder().decode(value)
    except (ValueError, RecursionError) as e:
        raise ProviderError(f"Malformed reply from provider: {e}") from e
    if not isinstance(obj, dict):
        raise ProviderError("Expected a JSON object from provider")
    return obj


def parse_call(name, args, call_id=None):
    error = ""
    if isinstance(args, str):
        try:
            args = wire_decoder().decode(args or "{}")
        except (ValueError, RecursionError):
            error = "Invalid JSON in tool arguments. Re-send this tool call with a JSON object."
            args = {}
    if not isinstance(args, dict):
        error = "Tool arguments must be a JSON object"
        args = {}
    c = Call(name if isinstance(name, str) else "", args, error=error)
    if isinstance(call_id, str) and call_id:
        c.id = call_id
    return c


def _clean(error, route):
    message = str(error)
    if route.aws_credentials:
        c = route.aws_credentials
        for secret in (c.token, c.secret, c.access):
            if secret:
                message = message.replace(secret, "[hidden]")
    for secret in (route.key, *route.headers.values()):
        if secret:
            message = message.replace(secret, "[hidden]")
    return clip(terminal(redact(message)), 800)


def _http_error(e: urllib.error.HTTPError, route):
    with e:
        raw = e.read(8192)
    try:
        obj = json.loads(raw)
        msg = obj.get("error", obj)
        detail = msg.get("message", str(e.reason)) if isinstance(msg, dict) else str(msg)
    except (ValueError, AttributeError):
        detail = str(e.reason)
    try:
        wait = max(0, float(e.headers.get("Retry-After", 0)))
    except ValueError:
        wait = 0
    return ProviderError(
        f"{route.name} HTTP {e.code}: {_clean(detail, route)}",
        status=e.code,
        transient=e.code in {408, 409, 429, 500, 502, 503, 504, 529},
        retry_after=wait,
    )


def records(fp, ndjson=False) -> Iterator[dict]:
    content_type = fp.headers.get("Content-Type", "").lower()
    if "application/vnd.amazon.eventstream" in content_type:
        from .cloud import bedrock_records

        yield from bedrock_records(fp)
    elif "text/event-stream" in content_type:
        for name, body in event_lines(fp):
            if body.strip() == "[DONE]":
                yield {"_done": True}
                break
            obj = parse_object(body)
            if name and "type" not in obj:
                obj["type"] = name
            yield obj
    elif ndjson or "ndjson" in content_type:
        while raw := fp.readline(16_000_001):
            if len(raw) > 16_000_000:
                raise ProviderError("JSON event too large")
            if raw.strip():
                yield parse_object(raw)
    else:
        raw = fp.read(32_000_001)
        if len(raw) > 32_000_000:
            raise ProviderError("Response too large")
        yield parse_object(raw)


class HTTPProvider:
    ndjson = False

    def __init__(self, route: Route):
        self.route = route

    def payload(self, request) -> tuple[str, dict, dict]:
        raise NotImplementedError

    def decode(self, events, delta) -> Reply:
        raise NotImplementedError

    def complete(self, request, delta) -> Reply:
        r = self.route
        if r.key_helper and not r.key and not r.aws_credentials:
            return authorized(
                r,
                lambda ready: type(self)(ready).complete(request, delta),
                getattr(delta, "cancelled", None),
            )
        if r.auth_required():
            raise ProviderError(
                f"Set {r.key_env} for {r.name} or choose another backend. "
                f".env に {r.key_env} を設定し、kiso setup で読み込み元を確認してください。"
            )
        endpoint, headers, payload = self.payload(request)
        if request.response_schema is not None:
            details = {"name": "kiso_step", "schema": request.response_schema, "strict": False}
            if r.backend == "openai":
                payload["response_format"] = {"type": "json_schema", "json_schema": details}
            elif r.backend == "responses":
                payload["text"] = {"format": {"type": "json_schema", **details}}
            elif r.backend == "ollama":
                payload["format"] = request.response_schema
            else:
                raise ProviderError(
                    "Schema tool format requires an OpenAI-compatible or Ollama backend"
                )
        if "temperature" in r.options:
            target = payload
            if r.backend == "gemini":
                target = payload["generationConfig"]
            if r.backend == "ollama":
                target = payload["options"]
            target["temperature"] = r.options["temperature"]
        headers.update(r.headers)
        headers["Content-Type"] = "application/json"
        headers["User-Agent"] = f"Kiso-Code/{__version__}"
        data = dumps(payload).encode()
        streamed = False
        cancelled = getattr(delta, "cancelled", None)

        def forward(text):
            nonlocal streamed
            if text:
                streamed = True
                delta(text)

        def checked(fp):
            for obj in records(fp, self.ndjson and r.stream):
                if cancelled is not None and cancelled.is_set():
                    raise Cancelled("Request cancelled")
                err = obj.get("error")
                if err or obj.get("type") == "error":
                    err = err or obj
                    value = err.get("message", err) if isinstance(err, dict) else err
                    kind = err.get("type", "") if isinstance(err, dict) else ""
                    raise ProviderError(
                        _clean(value, r), transient=kind in {"overloaded_error", "rate_limit_error"}
                    )
                yield obj

        import http.client

        for retry in range(r.retries + 1):
            if cancelled is not None and cancelled.is_set():
                raise Cancelled("Request cancelled")
            try:
                sent_headers = headers
                if r.aws_region:
                    from ..aws_auth import sign

                    sent_headers = sign(r, endpoint, headers, data)
                req = urllib.request.Request(endpoint, data=data, headers=sent_headers)
                with urlopen(req, r.timeout) as fp:
                    reply = self.decode(checked(fp), forward)
                if reply.stop in (
                    "refusal",
                    "content_filter",
                    "SAFETY",
                    "BLOCKLIST",
                    "RECITATION",
                    "PROHIBITED_CONTENT",
                    "MALFORMED_FUNCTION_CALL",
                ):
                    raise ProviderError(f"Provider stopped: {reply.stop}")
                if not reply.calls and not reply.text:
                    raise ProviderError(f"Empty model reply (stop: {reply.stop})")
                return reply
            except urllib.error.HTTPError as e:
                exc = _http_error(e, r)
            except (OSError, urllib.error.URLError, TimeoutError, http.client.HTTPException) as e:
                hint = ""
                if r.backend == "ollama" and loopback_url(r.base):
                    hint = "\nOllama が起動中か確認してください。別の接続先は kiso setup、体験版は kiso --demo で選べます。"
                exc = ProviderError(
                    f"{r.name} connection error: {_clean(e, r)}" + hint, transient=True
                )
            except ProviderError as e:
                exc = e
            except (UnicodeError, KeyError, TypeError, ValueError, AttributeError, IndexError) as e:
                raise ProviderError(f"Unexpected {r.backend} response: {_clean(e, r)}") from e
            if streamed:
                raise ProviderError(f"Interrupted after partial output: {exc}") from exc
            if not exc.transient or retry >= r.retries or exc.retry_after > 60:
                raise exc
            delay = max(exc.retry_after, min(8, 0.35 * 2**retry) + random.random() * 0.1)
            if cancelled is None:
                time.sleep(delay)
            else:
                cancelled.wait(delay)
        raise AssertionError("retry accounting")
