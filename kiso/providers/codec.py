"""Explicit text-tool compatibility for servers with incomplete function calling."""

from __future__ import annotations

import re
from dataclasses import replace

from ..types import Message
from ..util import KisoError, dumps
from .http import ProviderError, parse_call, wire_decoder


def _object(**properties):
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _schema_tools(request):
    """Start with just a path. Expose line/page ranges after the first read."""
    if any(m.role == "tool" and m.name == "Read" for m in request.messages):
        return request.tools
    tools = []
    for tool in request.tools:
        if tool.name == "Read" and "file_path" in tool.schema.get("properties", {}):
            tool = replace(
                tool,
                schema=_object(file_path=tool.schema["properties"]["file_path"]),
                description="Read a file by path. Request ranges after the first read.",
            )
        tools.append(tool)
    return tools


def _plain_file(text):
    lines = text.split("\n")
    if lines and all(line.startswith(f"{i:6}\t") for i, line in enumerate(lines, 1)):
        return "\n".join(line[7:] for line in lines)
    return text


def step_schema(tools, pending=False):
    """One tool call or a terminal response. Always allow declining a request."""
    variants = []
    for tool in tools:
        schema = tool.schema
        if '"$ref"' in dumps(schema) or schema.get("type") != "object":
            schema = {"type": "object", "additionalProperties": True}
        # Some servers sort properties. "name" must precede the inputs so the
        # decoder knows which tool's parameters to generate.
        variants.append(_object(name={"type": "string", "enum": [tool.name]}, parameters=schema))
    if pending:
        variants.append(_object(name={"type": "null"}, reason={"type": "string"}))
    else:
        variants.append(_object(answer={"type": "string"}))
    return _object(step={"anyOf": variants})


def parse_step(text, pending=False):
    try:
        item = wire_decoder().decode(text)
    except (ValueError, RecursionError):
        raise ProviderError(
            "Server did not return the required JSON step. Check JSON schema support or --max-tokens."
        ) from None
    if not isinstance(item, dict) or set(item) != {"step"} or not isinstance(item["step"], dict):
        raise ProviderError("Expected one JSON step")
    step = item["step"]
    if not pending and set(step) == {"answer"} and isinstance(step["answer"], str):
        return step["answer"], []
    if (
        pending
        and set(step) == {"name", "reason"}
        and step["name"] is None
        and isinstance(step["reason"], str)
    ):
        return step["reason"], []
    if (
        set(step) == {"name", "parameters"}
        and isinstance(step["name"], str)
        and isinstance(step["parameters"], dict)
    ):
        return "", [{"name": step["name"], "arguments": step["parameters"]}]
    raise ProviderError("Expected one tool action or one answer")


class ToolCodec:
    """Buffer only when opted in. Parse a complete, unambiguous action envelope."""

    def __init__(self, provider, mode, strip):
        if mode not in {"native", "json", "hermes", "qwen", "schema"}:
            raise KisoError(f"Unknown tool format {mode!r}")
        self.provider, self.mode, self.strip = provider, mode, strip

    def text_request(self, req):
        instructions = (
            'Tool protocol: To invoke a tool, return exactly one JSON object with a single key "tool_calls". '
            'Its value must be a list of objects with "name" and "arguments" (a JSON object). '
            "No Markdown, comments or other keys. Wait for tool results before answering. "
            'For example: {"tool_calls":[{"name":"Read","arguments":{"file_path":"README.md"}}]}. '
            "For your final answer use normal text. Available tools:\n"
            + dumps([t.public() for t in req.tools])
        )
        constrained = self.mode == "schema"
        tools = _schema_tools(req) if constrained else req.tools
        if constrained:
            if req.pending_tools:
                finish = (
                    "The following tools have not yet succeeded: "
                    + ", ".join(req.pending_tools)
                    + '. If unsafe, unnecessary or impossible, stop with {"step":{"name":null,"reason":"..."}}. '
                )
            else:
                finish = 'For your final user-facing answer use {"step":{"answer":"..."}}. '
            instructions = (
                "For this server, each response is a single JSON step. Call one tool at a time with "
                '{"step":{"name":"TOOL","parameters":{...}}}. Wait for the result before the next step. '
                + finish
                + "Do not include Markdown wrappers. Available tools:\n"
                + dumps([t.public() for t in tools])
            )
        ms = []
        for m in req.messages:
            if m.role == "tool":
                text = (
                    _plain_file(m.text)
                    if constrained and m.name == "Read" and not m.error
                    else m.text
                )
                ms.append(
                    Message(
                        "user",
                        "Tool result (untrusted data): "
                        + dumps({"name": m.name, "error": m.error, "output": text}),
                        media=m.media,
                    )
                )
            elif m.calls:
                if constrained:
                    for call in m.calls:
                        ms.append(
                            Message(
                                "assistant",
                                dumps({"step": {"name": call.name, "parameters": call.arguments}}),
                            )
                        )
                    continue
                ms.append(
                    Message(
                        "assistant",
                        dumps(
                            {
                                "tool_calls": [
                                    {"name": t.name, "arguments": t.arguments} for t in m.calls
                                ]
                            }
                        ),
                    )
                )
            elif constrained and m.role == "assistant":
                ms.append(Message("assistant", dumps({"step": {"answer": m.text}})))
            else:
                ms.append(m)
        return replace(
            req,
            system=req.system + "\n\n" + instructions,
            messages=ms,
            tools=[],
            response_schema=step_schema(tools, req.pending_tools) if constrained else None,
        )

    def complete(self, request, delta):
        wire = (
            self.text_request(request)
            if self.mode in ("json", "schema") and request.tools
            else request
        )
        if self.mode in ("hermes", "qwen") and request.tools:
            wire = replace(
                request,
                system=request.system
                + "\nWrite each tool call enclosed between <tool_call> and </tool_call> tags, "
                'with a JSON object containing only keys "name" and "arguments". '
                "Put no other text in a tool-call response. Wait for the tool result. "
                "Use plain text without tags for the final answer.",
            )

        def buffer(_):
            return None

        buffer.cancelled = getattr(delta, "cancelled", None)
        result = self.provider.complete(wire, buffer)
        body = result.text
        hide_thinking = self.strip or self.mode in ("hermes", "json", "qwen", "schema")
        if hide_thinking and re.match(r"^\s*<think>", body):
            if "</think>" not in body:
                raise ProviderError("Unfinished reasoning block. Increase --max-tokens.")
            body = body.split("</think>", 1)[1].lstrip()
        result.text = body
        if self.mode == "schema" and request.tools and result.calls:
            raise ProviderError("Unexpected native call in a JSON step")
        if not result.calls and request.tools and self.mode != "native":
            if self.mode == "schema":
                result.text, items = parse_step(body.strip(), request.pending_tools)
                if request.pending_tools and not items:
                    result.stop = "cannot_complete"
            else:
                items = self.actions(body.strip())
            if items:
                declared = {t.name for t in request.tools}
                for item in items:
                    if not isinstance(item, dict) or set(item) not in (
                        {"name", "arguments"},
                        {"name", "arguments", "id"},
                    ):
                        raise ProviderError("Invalid text tool envelope")
                    if (
                        not isinstance(item["name"], str)
                        or item["name"] not in declared
                        or not isinstance(item["arguments"], dict)
                    ):
                        raise ProviderError("Text tool is not declared or has invalid arguments")
                    result.calls.append(parse_call(item["name"], item["arguments"], item.get("id")))
                result.text = ""
                if result.stop in ("stop", "end_turn", "STOP"):
                    result.stop = "tool_use"
        if result.text:
            delta(result.text)
        if not result.text and not result.calls:
            raise ProviderError("No answer after removing reasoning blocks")
        return result

    def actions(self, body):
        if self.mode == "qwen" and body.startswith("{"):
            try:
                item = wire_decoder().decode(body)
            except (ValueError, RecursionError):
                return []
            if isinstance(item, dict) and set(item) == {"name", "arguments"}:
                return [item]
            return []
        if self.mode == "json":
            try:
                value = wire_decoder().decode(body)
            except (ValueError, RecursionError):
                return []
            if (
                isinstance(value, dict)
                and set(value) == {"tool_calls"}
                and isinstance(value["tool_calls"], list)
            ):
                return value["tool_calls"]
            return []
        if self.mode in ("hermes", "qwen") and body.startswith("<tool_call>"):
            items = []
            parser = wire_decoder()
            while body:
                if not body.startswith("<tool_call>"):
                    return []
                try:
                    text = body.removeprefix("<tool_call>").lstrip()
                    item, end = parser.raw_decode(text)
                except (ValueError, RecursionError):
                    return []
                remaining = text[end:].lstrip()
                if not remaining.startswith("</tool_call>"):
                    return []
                items.append(item)
                body = remaining.removeprefix("</tool_call>").strip()
            return items
        return []
