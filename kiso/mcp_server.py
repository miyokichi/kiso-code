"""Expose a selected subset of Kiso tools to another MCP client over stdio."""

from __future__ import annotations

import json
import sys

from . import __version__
from .agent import Agent
from .engine import Options
from .mcp import PROTOCOL
from .permissions import Policy
from .types import Call
from .util import KisoError, dumps, split_list

SERVABLE = {
    "Read",
    "Glob",
    "Grep",
    "Write",
    "Edit",
    "MultiEdit",
    "NotebookEdit",
    "Bash",
    "PowerShell",
    "LSP",
    "TaskCreate",
    "TaskGet",
    "TaskUpdate",
    "TaskList",
    "TodoWrite",
    "WebSearch",
    "WebFetch",
}


def dispatch(a, method, params):
    if method == "initialize":
        requested = params.get("protocolVersion")
        return {
            "protocolVersion": requested
            if requested in {PROTOCOL, "2025-06-18", "2025-03-26", "2024-11-05"}
            else PROTOCOL,
            "serverInfo": {"name": "kiso", "version": __version__},
            "capabilities": {"tools": {"listChanged": False}},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {
            "tools": [
                {"name": t.name, "description": t.description, "inputSchema": t.schema}
                for t in a.runner.available().values()
                if t.name in SERVABLE
            ]
        }
    if method == "tools/call":
        name = params["name"]
        if name not in SERVABLE:
            raise KisoError("Tool is unavailable in MCP server mode")
        if a.files.checkpoint is None:
            a.files.checkpoint = a.store.checkpoint(a.sid, "MCP tool calls")
        result = a.runner.call(Call(name, params.get("arguments", {})))
        items = [{"type": "text", "text": result.text}]
        items.extend(
            {"type": "image", "data": m.data, "mimeType": m.mime}
            for m in result.media
            if m.mime.startswith("image/")
        )
        return {"content": items, "isError": result.error}
    raise NotImplementedError(method)


def run(config, tools, mode):
    allowed = split_list(tools)
    if set(allowed) - SERVABLE:
        raise KisoError(
            "Unknown or unavailable MCP tool: " + ", ".join(sorted(set(allowed) - SERVABLE))
        )
    options = Options(persist=False, strict_mcp=True, disable_slash=True)
    with Agent(
        config,
        options=options,
        policy=Policy(config, mode=mode, tools=allowed),
        route=config.route(backend="demo"),
    ) as a:
        for raw in sys.stdin:
            obj = {"jsonrpc": "2.0", "id": None}
            try:
                request = json.loads(raw)
                if "id" not in request:
                    continue
                obj["id"] = request["id"]
                obj["result"] = dispatch(a, request["method"], request.get("params", {}))
            except NotImplementedError:
                obj["error"] = {"code": -32601, "message": "Method not found"}
            except (KisoError, OSError, TypeError, ValueError, KeyError) as e:
                obj["error"] = {"code": -32602, "message": str(e)}
            print(dumps(obj), flush=True)
    return 0
