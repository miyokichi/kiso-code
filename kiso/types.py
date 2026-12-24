"""Provider-neutral conversation and public extension interfaces."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol

from .util import uid

EventSink = Callable[[dict], None]
Delta = Callable[[str], None]


@dataclass
class Call:
    name: str
    arguments: dict
    id: str = field(default_factory=lambda: "call_" + uid().replace("-", "")[:20])
    error: str = ""


@dataclass
class Media:
    mime: str
    data: str  # base64


@dataclass
class Message:
    role: str
    text: str = ""
    calls: list[Call] = field(default_factory=list)
    call_id: str = ""
    name: str = ""
    error: bool = False
    media: list[Media] = field(default_factory=list)
    native: dict = field(default_factory=dict)  # provider-specific signatures for replay
    id: str = field(default_factory=uid)
    display_text: str | None = None  # Draft before skill and attachment expansion.

    @classmethod
    def decode(cls, item: dict):
        return cls(
            **{
                **item,
                "calls": [Call(**c) for c in item.get("calls", [])],
                "media": [Media(**c) for c in item.get("media", [])],
            }
        )

    def encode(self):
        data = asdict(self)
        if self.display_text is None:
            data.pop("display_text")
        return data

    def public(self) -> dict:
        blocks = []
        if self.text:
            blocks.append({"type": "text", "text": self.text})
        for m in self.media:
            blocks.append(
                {
                    "type": "document" if m.mime == "application/pdf" else "image",
                    "source": {"type": "base64", "media_type": m.mime, "data": m.data},
                }
            )
        for c in self.calls:
            blocks.append({"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments})
        if self.role == "tool":
            blocks = [
                {
                    "type": "tool_result",
                    "tool_use_id": self.call_id,
                    "content": blocks if self.media else self.text,
                    "is_error": self.error,
                }
            ]
        return {"role": "user" if self.role == "tool" else self.role, "content": blocks}


@dataclass
class Usage:
    input_tokens: int = 0  # excludes cache hits and writes
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0
    estimated: bool = False

    def add(self, other: Usage):
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cache_read_input_tokens += other.cache_read_input_tokens
        self.cache_creation_input_tokens += other.cache_creation_input_tokens
        self.estimated |= other.estimated

    def cost(self, rates: list[float] | None):
        if rates is None:
            return None
        inp, out, *cache = rates
        read, create = (cache + [inp, inp])[:2]
        return (
            inp * self.input_tokens
            + out * self.output_tokens
            + read * self.cache_read_input_tokens
            + create * self.cache_creation_input_tokens
        ) / 1_000_000


@dataclass
class Reply:
    text: str = ""
    calls: list[Call] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    stop: str = "end_turn"
    native: dict = field(default_factory=dict)

    def message(self):
        return Message("assistant", self.text, self.calls, native=self.native)


@dataclass
class Tool:
    name: str
    description: str
    schema: dict

    def public(self):
        return {"name": self.name, "description": self.description, "input_schema": self.schema}


@dataclass
class Request:
    system: str
    messages: list[Message]
    tools: list[Tool] = field(default_factory=list)
    max_tokens: int = 8192
    effort: str | None = None
    response_schema: dict | None = None
    pending_tools: tuple[str, ...] = ()


class Provider(Protocol):
    def complete(self, request: Request, delta: Delta) -> Reply: ...


@dataclass
class Output:
    text: str
    error: bool = False
    media: list[Media] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class Result:
    session_id: str
    result: str = ""
    is_error: bool = False
    subtype: str = "success"
    num_turns: int = 0
    duration_ms: int = 0
    duration_api_ms: int = 0
    usage: Usage = field(default_factory=Usage)
    total_cost_usd: float | None = 0.0
    structured_output: Any = None
    permission_denials: list[dict] = field(default_factory=list)
    model: str = ""
    stop_reason: str = ""
    modelUsage: dict = field(default_factory=dict)
    tool_successes: dict[str, int] = field(default_factory=dict)
    verification: dict | None = None

    def public(self):
        return {"type": "result", **asdict(self)}
