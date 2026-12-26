"""Model Context Protocol client: discovery, tools, prompts, resources and events."""

from __future__ import annotations

import collections
import os
import re
import threading
from pathlib import Path

from . import __version__
from .jobs import child_env
from .mcp_auth import NeedsLogin, OAuth, has_header
from .rpc import EventStream, HostRPC, RPCError, Stdio, StreamHTTP
from .types import Media, Output, Tool
from .util import KisoError, clip, digest, dumps, load_json, number, safe_name

PROTOCOL = "2025-11-25"


def expand_env(value, getenv=os.getenv):
    if isinstance(value, dict):
        return {k: expand_env(v, getenv) for k, v in value.items()}
    if isinstance(value, list):
        return [expand_env(v, getenv) for v in value]
    if not isinstance(value, str):
        return value

    def sub(m):
        found = getenv(m[1])
        if found is not None:
            return found
        if m[2] is not None:
            return m[2]
        raise KisoError(f"Missing environment variable {m[1]}")

    return re.sub(r"\$\{([A-Za-z_]\w*)(?::-([^}]*))?\}", sub, value)


def _name(name):
    name = re.sub(r"[^a-zA-Z0-9_-]", "_", name)
    return name if len(name) <= 64 else name[:53] + "_" + digest(name.encode())[:10]


def configs(config, extra=(), plugin=None, strict=False):
    if config.restricted or config.safe:
        return {}
    obj = {}
    if not strict and not config.safe:
        obj.update(plugin or {})
        obj.update(config.data.get("mcpServers", {}))
        if not config.bare and config.trusted:
            path = config.root / ".mcp.json"
            if path.is_file() and path.resolve().is_relative_to(config.root):
                obj.update(load_json(path).get("mcpServers", {}))
    for v in extra:
        d = load_json(v, label="MCP configuration")
        obj.update(d.get("mcpServers", d))
    for name, opt in obj.items():
        safe_name(name, "MCP server name")
        if not isinstance(opt, dict):
            raise KisoError("Expected an MCP server object")
    from .integrations import configure

    return configure(config, obj)


def paginate(rpc, method, key, extra=None):
    params = dict(extra or {})
    items = []
    for _ in range(64):
        result = rpc.request(method, params)
        if not isinstance(result, dict) or not isinstance(result.get(key), list):
            raise RPCError(f"Malformed {method} result")
        items.extend(result[key])
        cursor = result.get("nextCursor")
        if not cursor:
            return items
        if params.get("cursor") == cursor:
            raise RPCError("MCP server returned a repeated cursor")
        params["cursor"] = cursor
    raise RPCError("MCP server exceeded the page limit")


class MCP:
    def __init__(self, config, servers):
        self.config, self.servers = config, servers
        self.clients = {}
        self.info = {}
        self.failures = {}
        self.needs_login = set()
        self.tools = {}
        self.mapping = {}
        self.prompts = {}
        self.interactive = False
        self.reserved = {}
        self.refresh_failures = {}
        self.events = collections.deque(maxlen=1000)
        self.lock = threading.RLock()
        self.elicit = None
        self.sdk_exchange = None
        self.managed = {k: v for k, v in servers.items() if v.get("type") == "sdk"}

    def declare_sdk(self, names, settings):
        """The TypeScript SDK declares its in-process servers during initialize."""
        if not isinstance(names, list) or not isinstance(settings, dict):
            raise KisoError("Invalid SDK MCP configuration")
        if names and (self.config.safe or self.config.restricted):
            raise KisoError("MCP is disabled in this mode")
        staged = {}
        for name in names:
            safe_name(name, "MCP server name")
            if name in self.servers and name not in self.managed:
                raise KisoError("SDK server would replace a configured MCP server")
            spec = settings.get(name, {})
            if not isinstance(spec, dict):
                raise KisoError("Invalid SDK server settings")
            cfg = {**self.managed.get(name, {}), "type": "sdk", "name": name}
            if type(spec.get("timeout")) in (int, float) and spec["timeout"] >= 1000:
                cfg["timeout"] = min(spec["timeout"] / 1000, 1200)
            if isinstance(spec.get("tools"), list):
                current = cfg.get("tools")
                cfg["tools"] = (current if isinstance(current, list) else []) + spec["tools"]
            staged[name] = cfg
        self.managed.update(staged)
        self.servers.update(staged)

    def set_managed(self, entries):
        """Replace SDK-managed servers without taking over servers from settings."""
        if self.config.safe or self.config.restricted:
            raise KisoError("MCP is disabled in this mode")
        if not isinstance(entries, dict):
            raise KisoError("Expected a dictionary of MCP servers")
        staged, errors = {}, {}
        for name, spec in entries.items():
            try:
                safe_name(name, "MCP server name")
                if name in self.servers and name not in self.managed:
                    raise KisoError("Server already configured by the session")
                if not isinstance(spec, dict):
                    raise KisoError("Expected an object")
                spec = spec.copy()
                kind = spec.get("type", "stdio")
                if kind not in ("sdk", "http", "sse", "stdio", "streamable-http"):
                    raise KisoError("Unsupported SDK server transport")
                if kind == "sdk":
                    if spec.get("name", name) != name:
                        raise KisoError("SDK server name mismatch")
                    spec["name"] = name
                if "timeout" in spec:
                    ms = number(spec.pop("timeout"), "MCP timeout in ms")
                    if ms >= 1000:
                        spec["timeout"] = min(ms / 1000, 1200)
                staged[name] = spec
            except KisoError as exc:
                errors[name] = str(exc)
        with self.lock:
            removed = [k for k, v in self.managed.items() if k not in staged or staged[k] != v]
            for name in removed:
                self.disconnect(name)
                self.servers.pop(name, None)
            added = []
            self.managed = staged
            for name, cfg in staged.items():
                if name in self.clients:
                    continue
                self.disconnect(name)
                self.servers[name] = cfg
                try:
                    self.connect(name)
                    added.append(name)
                except (OSError, KisoError, ValueError, KeyError, TypeError, AttributeError) as exc:
                    self._failure(name, exc)
                    errors[name] = self.failures[name]
        return {"added": added, "removed": removed, "errors": errors}

    def restriction(self, name):
        """Host policy can require approval or deny. It never expands local grants."""
        if name not in self.mapping:
            return None
        server, original = self.mapping[name]
        decision = None
        cfg = self.servers[server]
        rules = cfg.get("tools")
        for item in rules if isinstance(rules, list) else []:
            if not isinstance(item, dict) or item.get("name") not in (name, original, "*"):
                continue
            if (
                item.get("permission_policy") == "always_deny"
                or item.get("org_max_permission") == "blocked"
            ):
                return "deny"
            if (
                item.get("permission_policy") == "always_ask"
                or item.get("org_max_permission") == "ask"
                or (cfg.get("type") == "sdk" and item.get("permission_policy") != "always_allow")
            ):
                decision = "ask"
        return decision

    def _handle(self, method, params):
        if method == "roots/list":
            return {"roots": [{"uri": self.config.root.as_uri(), "name": self.config.root.name}]}
        if method == "elicitation/create":
            return self.elicit(params) if self.elicit else {"action": "decline"}
        raise RPCError(f"Unsupported MCP method {method}")

    def connect(self, name):
        with self.lock:
            if name in self.clients:
                return self.clients[name]
            if name not in self.servers:
                raise KisoError(f"Unknown MCP server: {name}")
            cfg = expand_env(self.servers[name], self.config.getenv)
            if cfg.get("disabled"):
                raise KisoError("Server disabled")
            timeout = number(cfg.get("timeout", 30), "MCP timeout", minimum=0.01, maximum=1200)
            kind = cfg.get("type", "http" if "url" in cfg else "stdio")
            if kind == "stdio":
                argv = [cfg["command"], *cfg.get("args", [])]
                rpc = Stdio(
                    argv,
                    self.config.cwd / Path(cfg.get("cwd", ".")),
                    child_env(self.config, cfg.get("env")),
                    timeout,
                    self._handle,
                )
            elif kind in ("http", "streamable-http", "streamableHttp", "sse"):
                auth = None
                binding = self.config.data.get("mcpTokens", {}).get(name)
                if binding:
                    from .mcp_auth import _endpoint

                    key = binding.get("keyEnv", "")
                    if (
                        binding.get("url") != _endpoint(cfg["url"])
                        or not re.fullmatch(r"KISO_MCP_[0-9A-F]{16}_TOKEN", key)
                        or has_header(cfg)
                        or any(str(k).lower() == "host" for k in cfg.get("headers", {}))
                    ):
                        raise KisoError("MCP token and server address do not match")
                    token = self.config.secret(key)
                    if not token:
                        raise KisoError("Missing MCP bearer token")
                    cfg["headers"] = {**cfg.get("headers", {}), "Authorization": "Bearer " + token}
                elif not self.config.bare and not has_header(cfg):
                    auth = OAuth(self.config.home, name, cfg)
                transport = EventStream if kind == "sse" else StreamHTTP
                rpc = transport(
                    cfg["url"], cfg.get("headers", {}), timeout, self._handle, auth=auth
                )
            elif kind == "sdk" and self.sdk_exchange:
                rpc = HostRPC(name, self.sdk_exchange, timeout, self._handle)
            else:
                raise KisoError(f"Unsupported MCP transport: {kind}")
            try:
                info = rpc.request(
                    "initialize",
                    {
                        "protocolVersion": PROTOCOL,
                        "clientInfo": {"name": "kiso", "version": __version__},
                        "capabilities": {
                            "roots": {"listChanged": False},
                            "elicitation": {"form": {}},
                        },
                    },
                )
                if isinstance(rpc, StreamHTTP):
                    rpc.protocol = info.get("protocolVersion", PROTOCOL)
                rpc.notify("notifications/initialized")
                caps = info.get("capabilities", {})
                self._update_lists(name, rpc, caps, initial=True)
                self.clients[name] = rpc
                self.info[name] = info
                self.failures.pop(name, None)
                self.needs_login.discard(name)
                return rpc
            except BaseException:
                rpc.close()
                raise

    def _failure(self, name, error):
        self.failures[name] = clip(str(error), 400)
        if isinstance(error, NeedsLogin):
            self.needs_login.add(name)

    def _update_lists(self, name, rpc, sections, *, initial=False):
        """Stage all pages and validate names before replacing a server's lists."""
        tools, mapping, prompts = self.tools, self.mapping, self.prompts
        if "tools" in sections:
            try:
                listed = paginate(rpc, "tools/list", "tools")
            except RPCError as exc:
                # A TS SDK host can advertise tools before registering its first handler.
                if not initial or not isinstance(rpc, HostRPC) or exc.code != -32601:
                    raise
                listed = []
            mapping = {k: v for k, v in self.mapping.items() if v[0] != name}
            tools = {k: self.tools[k] for k in mapping}
            for spec in listed:
                raw = spec["name"]
                schema = spec.get("inputSchema", {"type": "object", "properties": {}})
                if not isinstance(raw, str) or not raw or not isinstance(schema, dict):
                    raise RPCError("Invalid MCP tool definition")
                key = _name(f"mcp__{name}__{raw}")
                if (
                    key in mapping
                    or key in self.reserved
                    or key in self.mapping
                    and self.mapping[key] != (name, raw)
                ):
                    raise RPCError(f"MCP tool name collision: {key}")
                tools[key] = Tool(key, clip(spec.get("description") or key, 2500), schema)
                mapping[key] = (name, raw)
        if "prompts" in sections:
            prompts = {k: v for k, v in self.prompts.items() if v[0] != name}
            for spec in paginate(rpc, "prompts/list", "prompts"):
                raw = spec["name"]
                if not isinstance(raw, str) or not raw or not raw.isprintable():
                    raise RPCError("Invalid MCP prompt name")
                key = f"mcp__{name}__{raw}"
                if key in prompts:
                    raise RPCError(f"MCP prompt name collision: {key}")
                prompts[key] = (name, spec)
        self.tools, self.mapping, self.prompts = tools, mapping, prompts
        self.refresh_failures.pop(name, None)

    def refresh(self):
        """Consume a bounded snapshot on the calling thread, never on the RPC reader."""
        with self.lock:
            for name, rpc in list(self.clients.items()):
                dirty = set()
                for _ in range(len(rpc.notices)):
                    obj = rpc.notices.popleft()
                    method = obj["method"]
                    self.events.append(
                        {"server": name, "method": method, "params": obj.get("params", {})}
                    )
                    if method == "notifications/tools/list_changed":
                        dirty.add("tools")
                    if self.interactive and method == "notifications/prompts/list_changed":
                        dirty.add("prompts")
                    # Resources are always listed on demand, without a client cache.
                dirty.intersection_update(self.info.get(name, {}).get("capabilities", {}))
                if not dirty:
                    continue
                try:
                    self._update_lists(name, rpc, dirty)
                except (OSError, KisoError, ValueError, KeyError, TypeError, AttributeError) as exc:
                    self.refresh_failures[name] = clip(str(exc), 400)
                    self.events.append(
                        {
                            "server": name,
                            "method": "notifications/kiso/refresh_error",
                            "params": {"message": self.refresh_failures[name]},
                        }
                    )

    def discover(self):
        for name, opt in self.servers.items():
            if opt.get("disabled") or name in self.clients or name in self.failures:
                continue
            try:
                self.connect(name)
            except (OSError, KisoError, ValueError, KeyError, TypeError, AttributeError) as e:
                self._failure(name, e)
        return list(self.tools.values())

    def status(self):
        return {
            name: {
                "status": "connected"
                if name in self.clients
                else "disabled"
                if cfg.get("disabled")
                else "needs-auth"
                if name in self.needs_login
                else "error"
                if name in self.failures
                else "pending",
                "tools": [k for k, (n, _) in self.mapping.items() if n == name],
                "error": self.failures.get(name),
                **(
                    {"refresh_error": self.refresh_failures[name]}
                    if name in self.refresh_failures
                    else {}
                ),
            }
            for name, cfg in self.servers.items()
        }

    def sdk_status(self):
        self.refresh()
        result = []
        for name, status in self.status().items():
            obj = {
                "name": name,
                "status": status["status"],
                "tools": [
                    {"name": self.mapping[key][1], "description": self.tools[key].description}
                    for key in status["tools"]
                ],
            }
            if status["error"]:
                obj.update(
                    status="needs-auth" if name in self.needs_login else "failed",
                    error=status["error"],
                )
            if info := self.info.get(name, {}).get("serverInfo"):
                obj["serverInfo"] = info
            result.append(obj)
        return {"mcpServers": result}

    def toggle(self, name, enabled):
        with self.lock:
            if name not in self.servers or not isinstance(enabled, bool):
                raise KisoError("Expected a configured MCP server and boolean enabled")
            self.disconnect(name)
            self.servers[name] = {**self.servers[name], "disabled": not enabled}
            if enabled:
                try:
                    self.connect(name)
                except (OSError, KisoError, ValueError, KeyError, TypeError, AttributeError) as e:
                    self._failure(name, e)
                    raise KisoError(self.failures[name]) from e

    def call(self, name, args):
        if name not in self.mapping:
            raise KisoError(f"No such MCP tool: {name}")
        server, original = self.mapping[name]
        payload = {"name": original, "arguments": args}
        rpc = self.connect(server)
        try:
            result = rpc.request("tools/call", payload)
        except NeedsLogin as e:
            self.disconnect(server)
            self._failure(server, e)
            raise
        except RPCError as e:
            # Streamable HTTP defines 404 with a session ID as expiration.
            # Never replay an ambiguous network failure or a tool-level error.
            if not (e.code == 404 and isinstance(rpc, StreamHTTP) and rpc.session):
                raise
            self.disconnect(server)
            new = self.connect(server)
            if self.mapping.get(name) != (server, original):
                raise KisoError("MCP tool no longer exists after reconnect")
            result = new.request("tools/call", payload)
        return self.parse_output(result)

    @staticmethod
    def parse_output(result):
        text, media = [], []
        for part in result.get("content", []):
            kind = part.get("type")
            if kind == "text":
                text.append(part["text"])
            elif kind == "image" and len(part.get("data", "")) <= 8_000_000:
                media.append(Media(part["mimeType"], part["data"]))
            elif kind == "resource":
                text.append(part["resource"].get("text", part["resource"].get("uri", "")))
            elif kind == "resource_link":
                text.append(part["uri"])
        if result.get("structuredContent") is not None:
            value = dumps(result["structuredContent"])
            if value not in text:
                text.append(value)
        return Output(
            clip("\n".join(text)) or "(empty response)", bool(result.get("isError")), media
        )

    def resources(self, server=None):
        out = []
        for name in [server] if server else list(self.clients):
            rpc = self.connect(name)
            if "resources" in self.info[name].get("capabilities", {}):
                out.extend(
                    dict(x, server=name) for x in paginate(rpc, "resources/list", "resources")
                )
        return out

    def read(self, server, uri):
        result = self.connect(server).request("resources/read", {"uri": uri})
        text, media = [], []
        for obj in result.get("contents", []):
            if "text" in obj:
                text.append(obj["text"])
            elif obj.get("mimeType", "").startswith("image/") and "blob" in obj:
                media.append(Media(obj["mimeType"], obj["blob"]))
            else:
                text.append(obj.get("uri", "Binary resource"))
        return Output(clip("\n".join(text)), media=media)

    def prompt(self, key, args):
        import shlex

        name, info = self.prompts[key]
        fields = info.get("arguments", [])
        words = shlex.split(args) if len(fields) > 1 else [args]
        data = {k["name"]: v for k, v in zip(fields, words)}
        r = self.connect(name).request("prompts/get", {"name": info["name"], "arguments": data})
        return "\n".join(m["content"].get("text", "") for m in r.get("messages", []))

    def notices(self):
        with self.lock:
            self.refresh()
            out = list(self.events)
            self.events.clear()
            return out

    def disconnect(self, name):
        with self.lock:
            if name in self.clients:
                self.clients.pop(name).close()
            self.failures.pop(name, None)
            self.refresh_failures.pop(name, None)
            self.needs_login.discard(name)
            self.info.pop(name, None)
            for key, (srv, _) in list(self.mapping.items()):
                if srv == name:
                    self.tools.pop(key, None)
                    self.mapping.pop(key)
            self.prompts = {k: v for k, v in self.prompts.items() if v[0] != name}

    def close(self):
        for name in list(self.clients):
            self.disconnect(name)
