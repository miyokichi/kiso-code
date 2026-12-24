"""Per-request adapter hints. Keep the original schemas for local validation."""

from __future__ import annotations

import re
from dataclasses import replace

from .util import KisoError, clip

FAMILIES = {
    "anthropic": "messages",
    "bedrock": "messages",
    "foundry": "messages",
    "vertex": "messages",
    "openai": "chat",
    "responses": "responses",
    "gemini": "gemini",
    "ollama": "local",
}
HINTS = {
    "messages": "Use separate tool_use blocks for independent reads. Wait for their tool results before editing. Reuse earlier observations.",
    "responses": "Issue function calls using the supplied JSON schemas. Do not repeat a call after its function output. Cite changed paths in the final response.",
    "chat": "Pass an object matching each tool's parameters. Batch independent reads only. Wait for results before dependent changes.",
    "gemini": "Use functionCall parts with named arguments. Match function responses to calls before using the results. Keep the final answer separate from tool calls.",
    "local": "Work in small steps. Call one tool, wait for its result, then decide the next action. Never simulate tool output.",
}


def strategy(route, mode="auto"):
    if mode not in ("auto", "compact", "off"):
        raise KisoError("Use auto, compact or off for tuning")
    if mode == "off" or route.backend not in FAMILIES:
        return "off"
    if mode == "compact":
        return "compact"
    if route.backend in {"ollama", "openai", "responses"} and (
        route.window <= 16384
        or re.search(r"(?:^|[:-])(?:0\.\d+|[1-8](?:\.\d+)?)b\b", route.model, re.IGNORECASE)
    ):
        return "compact"
    return FAMILIES[route.backend]


def _brief(schema):
    # Trim annotations, never keys named "description" in a properties map.
    if not isinstance(schema, dict):
        return schema
    doc = schema.copy()
    if isinstance(doc.get("description"), str):
        doc["description"] = clip(doc["description"], 100)
    for key in ("examples", "title", "$comment"):
        doc.pop(key, None)
    if isinstance(doc.get("properties"), dict):
        doc["properties"] = {k: _brief(v) for k, v in doc["properties"].items()}
    if "items" in doc:
        doc["items"] = _brief(doc["items"])
    return doc


def prepare(route, request, mode, *, hints=True):
    selected = strategy(route, mode)
    prepared = replace(request)
    if selected == "off":
        return prepared
    if selected == "compact":
        prepared.tools = [
            replace(t, description=clip(t.description, 160), schema=_brief(t.schema))
            for t in request.tools
        ]
    if hints and request.tools:
        hint = HINTS["local" if selected == "compact" else selected]
        if route.options.get("toolFormat", "native") != "native":
            hint = "Use this adapter's tool format exactly. Call one tool at a time and wait for the real output."
        prepared.system = request.system + "\n" + hint
    effort = request.effort
    if effort in {"ultra", "max", "xhigh"}:
        if selected == "messages":
            prepared.effort = "max" if effort == "max" else "high"
        elif route.backend in {"openai", "responses"} and route.model.startswith("gpt-5."):
            prepared.effort = "xhigh"
        else:
            prepared.effort = "high"
    return prepared
