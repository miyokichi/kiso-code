"""Deterministic backends for smoke tests, embedders and CI without keys."""

from __future__ import annotations

import json
from pathlib import Path
from threading import Lock

from ..types import Call, Reply, Usage
from ..util import KisoError, clip
from .http import ProviderError, parse_call


class Script:
    """Respond with one object per provider request (including tool continuations)."""

    def __init__(self, items):
        self.items = iter(items)
        self.lock = Lock()
        self.requests = []

    @classmethod
    def from_path(cls, path):
        try:
            text = Path(path).expanduser().read_text(encoding="utf-8-sig")
            data = (
                json.loads(text)
                if text.lstrip().startswith("[")
                else [json.loads(x) for x in text.splitlines() if x.strip()]
            )
        except (OSError, ValueError) as e:
            raise KisoError(f"Cannot read script: {e}") from e
        return cls(data)

    def complete(self, request, delta):
        with self.lock:
            self.requests.append(request)
            try:
                item = next(self.items)
            except StopIteration:
                raise ProviderError("Script exhausted") from None
        if callable(item):
            item = item(request)
        if isinstance(item, str):
            item = {"text": item}
        if isinstance(item, Reply):
            reply = item
        elif isinstance(item, dict):
            if item.get("error"):
                raise ProviderError(
                    item["error"],
                    status=item.get("status", 0),
                    transient=item.get("transient", False),
                )
            calls = [
                parse_call(c["name"], c.get("arguments", c.get("input", {})), c.get("id"))
                for c in item.get("calls", [])
            ]
            reply = Reply(
                item.get("text", ""),
                calls,
                Usage(**item.get("usage", {})),
                item.get("stop", "tool_use" if calls else "end_turn"),
            )
        else:
            raise ProviderError("Invalid script entry")
        if reply.text:
            delta(reply.text)
        return reply


class Demo:
    """An explicitly scripted, harmless demonstration, never an automatic fallback."""

    def complete(self, request, delta):
        last = request.messages[-1]
        names = {t.name for t in request.tools}
        if last.role == "user" and "Glob" in names:
            return Reply(calls=[Call("Glob", {"pattern": "*", "limit": 12})], stop="tool_use")
        if last.role == "tool":
            answer = "Kiso · offline demo\n" + clip(last.text, 1600)
        else:
            # A demo echo should not turn hidden attachments into a visible reply.
            draft = last.display_text if last.display_text is not None else last.text
            answer = "Kiso · offline demo (no model connected)\n" + clip(draft, 240)
        delta(answer)
        return Reply(answer)
