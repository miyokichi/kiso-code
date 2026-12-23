"""Anthropic Messages on Amazon Bedrock and Google Cloud, without cloud SDKs.

Credentials are supplied as short-lived tokens or Bedrock API keys by the
operator. Only explicitly configured helpers are run. No metadata probes.
"""

from __future__ import annotations

import base64
import binascii
import struct
import zlib
from urllib.parse import quote

from .anthropic import Anthropic
from .http import ProviderError, parse_object


def _headers(raw):
    result = {}
    offset = 0

    def take(n):
        nonlocal offset
        if offset + n > len(raw):
            raise ProviderError("Incomplete Amazon EventStream header")
        offset += n
        return raw[offset - n : offset]

    while offset < len(raw):
        name = take(take(1)[0]).decode("utf-8")
        if not name or name in result:
            raise ProviderError("Invalid Amazon EventStream header name")
        typ = take(1)[0]
        widths = {0: 0, 1: 0, 2: 1, 3: 2, 4: 4, 5: 8, 8: 8, 9: 16}
        if typ in (6, 7):
            n = int.from_bytes(take(2), "big")
            value = take(n)
        elif typ in widths:
            value = take(widths[typ])
        else:
            raise ProviderError("Invalid Amazon EventStream header type")
        result[name] = value.decode("utf-8") if typ == 7 else value
    return result


def _read(fp, n, *, optional=False):
    raw = bytearray()
    while len(raw) < n:
        value = fp.read(n - len(raw))
        if not value:
            if optional and not raw:
                return b""
            raise ProviderError("Truncated Amazon EventStream frame", transient=True)
        raw.extend(value)
    return bytes(raw)


def bedrock_records(fp):
    """Parse the Amazon EventStream envelope used by InvokeModelWithResponseStream."""
    while prelude := _read(fp, 12, optional=True):
        total, size, crc = struct.unpack(">III", prelude)
        if zlib.crc32(prelude[:8]) != crc:
            raise ProviderError("Invalid Amazon EventStream prelude checksum")
        if total < 16 or size > total - 16 or total > 64 * 1024 * 1024:
            raise ProviderError("Invalid or oversized Amazon EventStream frame")
        frame = _read(fp, total - 12)
        if zlib.crc32(frame[:-4], zlib.crc32(prelude)) != int.from_bytes(frame[-4:], "big"):
            raise ProviderError("Invalid Amazon EventStream message checksum")
        headers = _headers(frame[:size])
        data = parse_object(frame[size:-4])
        if headers.get(":message-type") in ("exception", "error"):
            kind = headers.get(
                ":exception-type", headers.get(":error-code", "Bedrock stream error")
            )
            retriable = kind in (
                "modelStreamErrorException",
                "throttlingException",
                "internalServerException",
                "serviceUnavailableException",
            )
            raise ProviderError(f"Bedrock {kind}", transient=retriable)
        if headers.get(":event-type") != "chunk" or not isinstance(data.get("bytes"), str):
            raise ProviderError("Unknown Bedrock event")
        try:
            yield parse_object(base64.b64decode(data["bytes"], validate=True))
        except binascii.Error as exc:
            raise ProviderError("Invalid Bedrock chunk data") from exc


class HostedMessages(Anthropic):
    def payload(self, request):
        r = self.route
        _, _, body = super().payload(request)
        body.pop("model")
        headers = {"Authorization": "Bearer " + r.key} if r.key else {}
        if r.options.get("betas"):
            body["anthropic_beta"] = list(r.options["betas"])
        ident = quote(r.model, safe="@-._")
        if r.backend == "bedrock":
            body["anthropic_version"] = r.options.get("version", "bedrock-2023-05-31")
            body.pop("stream")
            action = "invoke-with-response-stream" if r.stream else "invoke"
            headers["X-Amzn-Bedrock-Accept"] = "application/json"
            url = f"{r.base}/model/{ident}/{action}"
        else:
            body["anthropic_version"] = r.options.get("version", "vertex-2023-10-16")
            op = "streamRawPredict" if r.stream else "rawPredict"
            url = f"{r.base}/models/{ident}:{op}"
        return url, headers, body
