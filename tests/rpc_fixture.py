"""Tiny executable MCP or LSP peer for protocol tests. No external packages."""

import json
import sys

framed = sys.argv[-1] == "lsp"
dynamic = sys.argv[-1] == "dynamic"
stage = ""


def send(obj):
    raw = json.dumps({"jsonrpc": "2.0", **obj}, ensure_ascii=False).encode()
    if framed:
        raw = f"Content-Length: {len(raw)}\r\n\r\n".encode() + raw
    else:
        raw += b"\n"
    sys.stdout.buffer.write(raw)
    sys.stdout.buffer.flush()


def read():
    f = sys.stdin.buffer
    if framed:
        header = f.readline()
        if not header:
            return None
        n = int(header.partition(b":")[2].strip())
        f.readline()
        raw = f.read(n)
    else:
        raw = f.readline()
    return json.loads(raw) if raw else None


def reply(method, p):
    global stage
    if method == "initialize":
        return {
            "protocolVersion": "2025-11-25",
            "serverInfo": {"name": "fixture", "version": "1"},
            "capabilities": {"tools": {}, "prompts": {}, "resources": {}},
        }
    if method == "tools/list":
        if dynamic and stage:
            if stage == "broken":
                if p.get("cursor"):
                    return {}
                return {"tools": [{"name": "partial"}], "nextCursor": "broken-page"}
            if stage == "collision":
                return {"tools": [{"name": "echo"}, {"name": "set_a"}, {"name": "set.a"}]}
            return {"tools": [{"name": "echo"}, {"name": stage, "inputSchema": {"type": "object"}}]}
        if not p.get("cursor"):
            return {
                "tools": [
                    {"name": "echo", "description": "echo", "inputSchema": {"type": "object"}}
                ],
                "nextCursor": "second",
            }
        return {
            "tools": [
                {"name": "fault", "description": "error tool", "inputSchema": {"type": "object"}}
            ]
        }
    if method == "tools/call":
        if dynamic and (next_stage := p["arguments"].get("stage")):
            stage = next_stage
            for part in ("tools", "prompts", "tools", "resources"):
                send({"method": "notifications/" + part + "/list_changed"})
        send({"method": "notifications/message", "params": {"data": "ack"}})
        return {
            "content": [{"type": "text", "text": p["arguments"].get("text", "ok")}],
            "isError": p["name"] == "fault",
        }
    if method == "resources/list":
        if dynamic and stage:
            return {"resources": [{"uri": "test:///" + stage, "name": stage}]}
        return {"resources": [{"uri": "test:///foo", "name": "foo"}]}
    if method == "resources/read":
        return {"contents": [{"uri": p["uri"], "text": "body"}]}
    if method == "prompts/list":
        if dynamic and stage:
            return {"prompts": [{"name": stage}]}
        return {"prompts": [{"name": "hello", "arguments": [{"name": "name"}]}]}
    if method == "prompts/get":
        return {
            "messages": [
                {
                    "role": "user",
                    "content": {"type": "text", "text": "Hi " + p["arguments"]["name"]},
                }
            ]
        }
    if method == "textDocument/hover":
        return {"contents": "hover", "position": p["position"]}
    if method == "textDocument/didOpen":
        send(
            {
                "method": "textDocument/publishDiagnostics",
                "params": {
                    "uri": p["textDocument"]["uri"],
                    "diagnostics": [{"message": "fixture diagnostic"}],
                },
            }
        )
    if method == "exit":
        raise SystemExit(0)
    return None


if __name__ == "__main__":
    while obj := read():
        if "method" not in obj:
            continue
        result = reply(obj["method"], obj.get("params", {}))
        if "id" in obj:
            send({"id": obj["id"], "result": result})
