"""One language server per configured language, lazily started over stdio."""

from __future__ import annotations

import os
import time

from .files import _bytes
from .jobs import child_env
from .rpc import Stdio
from .util import KisoError, clip, dumps

OPERATIONS = {
    "goToDefinition": "definition",
    "findReferences": "references",
    "hover": "hover",
    "documentSymbol": "documentSymbol",
    "workspaceSymbol": "workspace/symbol",
    "goToImplementation": "implementation",
    "prepareCallHierarchy": "prepareCallHierarchy",
    "incomingCalls": "callHierarchy/incomingCalls",
    "outgoingCalls": "callHierarchy/outgoingCalls",
    "diagnostics": "diagnostic",
    "goToTypeDefinition": "typeDefinition",
}


class Languages:
    def __init__(self, config, policy, servers):
        self.config, self.policy, self.servers = config, policy, servers
        self.clients = {}
        self.versions = {}

    def _client(self, name, cfg):
        if name in self.clients:
            return self.clients[name]

        def handler(method, args):
            if method == "workspace/configuration":
                return [
                    cfg.get("settings", {}).get(x.get("section")) for x in args.get("items", [])
                ]
            if method in ("window/workDoneProgress/create", "client/registerCapability"):
                return None
            raise KisoError(f"Unsupported method {method}")

        client = Stdio(
            [cfg["command"], *cfg.get("args", [])],
            self.config.root,
            child_env(self.config, cfg.get("env")),
            cfg.get("timeout", 20),
            handler,
            framed=True,
        )
        try:
            client.request(
                "initialize",
                {
                    "processId": os.getpid(),
                    "rootUri": self.config.root.as_uri(),
                    "capabilities": {
                        "workspace": {"configuration": True},
                        "textDocument": {"publishDiagnostics": {}},
                        "general": {"positionEncodings": ["utf-16"]},
                    },
                    "initializationOptions": cfg.get("initializationOptions", {}),
                },
            )
            client.notify("initialized", {})
            if cfg.get("settings"):
                client.notify("workspace/didChangeConfiguration", {"settings": cfg["settings"]})
        except BaseException:
            client.close()
            raise
        self.clients[name] = client
        return client

    def connect(self):
        if len(self.servers) != 1:
            raise KisoError("Select a single language server")
        name, cfg = next(iter(self.servers.items()))
        return self._client(name, cfg)

    def run(self, args):
        p = self.policy.resolve(args.get("filePath") or args["file_path"])
        op = args["operation"]
        for name, cfg in self.servers.items():
            language = cfg.get("extensionToLanguage", {}).get(p.suffix)
            if language:
                break
        else:
            raise KisoError(f"No LSP server configured for {p.suffix}")
        client = self._client(name, cfg)
        uri = p.as_uri()
        text = _bytes(p).decode("utf-8-sig")
        version = self.versions.get(uri, 0) + 1
        self.versions[uri] = version
        doc = {"uri": uri}
        if version == 1:
            client.notify(
                "textDocument/didOpen",
                {"textDocument": {**doc, "version": 1, "languageId": language, "text": text}},
            )
        else:
            client.notify(
                "textDocument/didChange",
                {"textDocument": {**doc, "version": version}, "contentChanges": [{"text": text}]},
            )
        line = max(0, args.get("line", 1) - 1)
        content = text.splitlines()
        row = content[line] if line < len(content) else ""
        col = len(row[: max(0, args.get("character", 1) - 1)].encode("utf-16-le")) // 2
        params = {"textDocument": doc, "position": {"line": line, "character": col}}
        method = OPERATIONS[op]
        if op == "workspaceSymbol":
            params = {"query": args.get("query", "")}
        elif op == "documentSymbol":
            params = {"textDocument": doc}
        elif op == "findReferences":
            params["context"] = {"includeDeclaration": True}
        elif op in ("incomingCalls", "outgoingCalls"):
            items = client.request("textDocument/prepareCallHierarchy", params)
            if not items:
                return "No call hierarchy found"
            params = {"item": items[0]}
        elif op == "diagnostics":
            until = time.monotonic() + min(3, cfg.get("timeout", 20))
            while time.monotonic() < until:
                for notice in reversed(list(client.notices)):
                    obj = notice.get("params", {})
                    if (
                        notice["method"] == "textDocument/publishDiagnostics"
                        and obj.get("uri") == uri
                        and obj.get("version", version) == version
                    ):
                        return clip(dumps(obj["diagnostics"], True))
                time.sleep(0.03)
            params = {"textDocument": doc}
        if "/" not in method:
            method = "textDocument/" + method
        return clip(dumps(client.request(method, params), True))

    def close(self):
        for c in self.clients.values():
            try:
                c.timeout = 1
                c.request("shutdown")
                c.notify("exit")
            except (OSError, KisoError):
                pass
            c.close()
        self.clients.clear()
        self.versions.clear()
