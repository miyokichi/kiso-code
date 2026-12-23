"""Check trusted stream controls independently of any installed SDK."""

import base64
import io
import json
import os
from dataclasses import replace
from unittest.mock import Mock

from kiso.agent import Agent, Options
from kiso.io import Printer, StreamHost
from kiso.mcp import MCP
from kiso.permissions import Policy
from kiso.types import Call, Tool
from kiso.util import KisoError
from tests.test_core import Fixture


class Controls(Fixture):
    def setUp(self):
        super().setUp()
        # Agent shutdown can run hooks which need the fixture's open store.
        self.sessions = []

    def tearDown(self):
        try:
            for a in self.sessions:
                a.close()
        finally:
            super().tearDown()

    def session(self, *, config=None, options=None, **kwargs):
        c = config or self.config
        a = Agent(
            c,
            route=c.route(backend="demo"),
            store=self.db,
            options=options,
            policy=Policy(c, **kwargs),
        )
        self.sessions.append(a)
        self.stream = io.StringIO()
        self.host = StreamHost(a, Printer("stream-json", stream=self.stream))
        return a

    def control(self, action, *, error=False, **args):
        request = {"subtype": action, **args}
        self.host._control({"request_id": "tag", "request": request})
        reply = json.loads(self.stream.getvalue().splitlines()[-1])["response"]
        self.assertEqual(reply["request_id"], "tag")
        self.assertEqual(reply["subtype"], "error" if error else "success", reply)
        return reply.get("error" if error else "response")

    def test_byte_viewer_and_timestamp_edit_guard(self):
        a = self.session()
        self.control("initialize")
        path = self.root / "hello.txt"
        path.write_bytes("hello 日本".encode())
        when = path.stat().st_mtime_ns // 1_000_000
        fragment = self.control("read_file", path="hello.txt", max_bytes=7)
        self.assertEqual(fragment["absPath"], str(path))
        self.assertEqual(fragment["contents"], "hello \ufffd")
        self.assertTrue(fragment["truncated"])
        self.assertTrue(fragment["lossy"])
        raw = self.control("read_file", path=str(path), encoding="base64")
        self.assertEqual(base64.b64decode(raw["contents"]), path.read_bytes())
        self.assertFalse(raw["truncated"])
        self.assertNotIn(path, a.files.seen)
        self.control("seed_read_state", path=str(path), mtime=when - 1)
        self.assertNotIn(path, a.files.seen)
        self.control("seed_read_state", path=str(path), mtime=when)
        self.assertIn(path, a.files.seen)
        path.write_bytes(b"hello replacement")
        os.utime(path, ns=(when * 1_000_000, when * 1_000_000))
        args = {"file_path": str(path), "old_string": "hello", "new_string": "bye"}
        with self.assertRaisesRegex(KisoError, "Read"):
            a.files.edit("Edit", args)
        self.assertEqual(path.read_bytes(), b"hello replacement")

    def test_bad_viewer_parameters_and_unreadable_paths(self):
        self.session(deny=["Read(blocked)"], ask=["Read(review)"])
        for name in ("allowed", "blocked", "review", ".env"):
            (self.root / name).write_bytes(b"\xff")
        (self.home / "outside").write_text("private")
        (self.root / "link").symlink_to(self.home / "outside")
        for path in ("blocked", "review", ".env", "link", "../user/outside", ".", "absent"):
            self.control("read_file", path=path, error=True)
            self.control("seed_read_state", path=path, mtime=1, error=True)
        self.assertTrue(self.control("read_file", path="allowed")["lossy"])
        for args in ({"max_bytes": 0}, {"max_bytes": True}, {"encoding": "latin-1"}):
            self.control("read_file", path="allowed", error=True, **args)
        self.control("seed_read_state", path="allowed", mtime=True, error=True)
        self.session(tools=[])
        self.assertIn("disabled", self.control("read_file", path="allowed", error=True))

    def test_control_system_and_model_reset(self):
        a = self.session()
        self.control(
            "initialize",
            systemPrompt=["one", "two"],
            appendSystemPrompt="three",
            jsonSchema={"type": "object"},
            systemPromptSnapshot=False,
            excludeDynamicSections=True,
            forwardSubagentText=True,
        )
        self.assertIn("one\n\ntwo\n\nthree", a.system_prompt())
        self.assertTrue(a.options.forward_subagents)
        self.assertTrue(a.options.separate_context)
        self.assertFalse(a.options.prompt_snapshot)
        self.control("set_model", model="default", literal=True)
        self.assertEqual(a.engine.route.model, "default")
        self.control("set_model", model="default")
        self.assertEqual(a.engine.route.model, "demo")
        self.control("initialize", error=True)

    def fixture_plugin(self):
        root = self.root / "example"
        skill = root / "skills" / "inspect"
        skill.mkdir(parents=True)
        (root / "plugin.json").write_text('{"name":"fixture"}')
        (skill / "SKILL.md").write_text("---\ndescription: Inspect code\n---\nReview.")
        (root / ".mcp.json").write_text(
            json.dumps(
                {"mcpServers": {"unused": {"command": "not-a-real-program", "disabled": True}}}
            )
        )
        return {"type": "local", "path": str(root)}

    def test_plugin_stage_hold_reload_and_keep_on_failure(self):
        a = self.session()
        self.control("initialize")
        item = self.fixture_plugin()
        staged = self.control("reload_plugins", add_plugins=[item], hold_on_cache_impact=True)
        self.assertTrue(staged["held"])
        self.assertEqual(staged["cache_impact"]["mcp_servers_added"], ["fixture_unused"])
        self.assertNotIn("fixture", a.extensions.plugins)
        self.assertEqual(a.options.plugin_dirs, [])
        loaded = self.control("reload_plugins", add_plugins=[item])
        self.assertEqual(loaded["mcpServers"][0]["status"], "disabled")
        self.assertEqual(loaded["plugins"][0]["name"], "fixture")
        self.assertIn("fixture:inspect", a.extensions.skills)
        kept = a.extensions
        (self.root / "example/plugin.json").write_text("{")
        self.control("reload_plugins", error=True)
        self.assertIs(a.extensions, kept)
        self.assertIn("fixture:inspect", a.extensions.skills)

    def test_skip_plugin_mcp_and_refresh_skills(self):
        a = self.session()
        item = {**self.fixture_plugin(), "skipMcpDiscovery": True}
        loaded = self.control("reload_plugins", add_plugins=[item], hold_on_cache_impact=True)
        self.assertFalse(loaded["held"])
        self.assertIn("fixture", a.extensions.plugins)
        self.assertEqual(a.mcp.servers, {})
        self.assertEqual(self.control("reload_plugins")["mcpServers"], [])
        file = self.home / "skills/more/SKILL.md"
        file.parent.mkdir(parents=True)
        file.write_text("---\ndescription: Extra skill\n---\nCheck now.")
        self.assertIn("more", {s["name"] for s in self.control("reload_skills")["skills"]})
        file.unlink()
        self.assertNotIn("more", {s["name"] for s in self.control("reload_skills")["skills"]})
        self.assertIn("default", self.control("reload_output_styles")["available_output_styles"])

    def test_restricted_modes_disallow_external_extensions(self):
        item = self.fixture_plugin()
        for cfg in (replace(self.config, safe=True), replace(self.config, restricted=True)):
            a = self.session(config=cfg)
            self.control("reload_plugins", add_plugins=[item], error=True)
            self.control("mcp_set_servers", servers={"test": {"type": "sdk"}}, error=True)
            self.control("initialize", sdkMcpServers=["test"], error=True)
            self.assertFalse(a.mcp.servers)
            self.assertFalse(a.extensions.plugins)
            self.assertFalse(a.started)

    def test_read_ui_resources_requires_connected_approved_server(self):
        options = Options(mcp_configs=[{"mcpServers": {"local": {"disabled": True}}}])
        for allow in ([], ["ReadMcpResourceTool"]):
            agent = self.session(options=options, allow=allow)
            call = {"serverName": "local", "uri": "ui://app/index.html"}
            self.control("mcp_read_resource", **call, error=True)
            rpc = Mock()
            agent.mcp.clients["local"] = rpc
            rpc.request.return_value = {"contents": [{"text": "<p>app</p>"}]}
            self.control("mcp_read_resource", serverName="local", uri="file:///x", error=True)
            rpc.request.assert_not_called()
            result = self.control("mcp_read_resource", **call, error=not allow)
            if allow:
                self.assertEqual(result, rpc.request.return_value)
                rpc.request.assert_called_once_with("resources/read", {"uri": call["uri"]})
            else:
                rpc.request.assert_not_called()

    def test_managed_servers_isolate_launch_configuration(self):
        mcp = MCP(self.config, {"startup": {"type": "stdio", "disabled": True}})
        self.addCleanup(mcp.close)
        with self.assertRaises(KisoError):
            mcp.declare_sdk(["math", "startup"], {})
        self.assertEqual(set(mcp.servers), {"startup"})
        mcp.declare_sdk(
            ["math"],
            {
                "math": {
                    "timeout": 1800,
                    "tools": [{"name": "sum", "permission_policy": "always_ask"}],
                }
            },
        )
        self.assertEqual(mcp.servers["math"]["timeout"], 1.8)
        calls = []

        def exchange(req, timeout):
            rpc = req["message"]
            calls.append((req["server_name"], rpc["method"], timeout))
            if "id" not in rpc:
                return {}
            result = {"id": rpc["id"]}
            if rpc["method"] == "initialize":
                result["result"] = {"capabilities": {"tools": {}}}
            else:
                result["error"] = {
                    "message": "Method not found",
                    "code": -32601 if req["server_name"] != "broken" else -32000,
                }
            return {"mcp_response": result}

        mcp.sdk_exchange = exchange
        mcp.discover()
        self.assertEqual(calls[0], ("math", "initialize", 1.8))
        self.assertEqual(mcp.status()["math"]["status"], "connected")
        self.assertFalse(mcp.tools)
        change = mcp.set_managed(
            {
                "startup": {"type": "sdk"},
                "broken": {"type": "sdk"},
                "new": {"type": "sdk", "timeout": 3100},
            }
        )
        self.assertEqual(change["removed"], ["math"])
        self.assertEqual(change["added"], ["new"])
        self.assertEqual(set(change["errors"]), {"startup", "broken"})
        self.assertEqual(mcp.servers["new"]["timeout"], 3.1)
        self.assertNotIn("math", mcp.servers)
        self.assertEqual(mcp.status()["startup"]["status"], "disabled")
        self.assertEqual(set(mcp.set_managed({})["removed"]), {"new", "broken"})
        self.assertEqual(set(mcp.servers), {"startup"})

    def test_host_limits_never_relax_local_tool_permissions(self):
        key = "mcp__math__add"
        agent = self.session(allow=[key], mode="dontAsk")
        mcp = agent.mcp
        mcp.declare_sdk(["math"], {})
        mcp.tools[key] = Tool(key, "Add", {"type": "object"})
        mcp.mapping[key] = ("math", "add")
        self.assertEqual(agent.runner.decide(key, {}).action, "allow")
        for spec, expected in [
            ({"permission_policy": "always_ask"}, "ask"),
            ({"permission_policy": "unknown"}, "ask"),
            ({"permission_policy": "always_deny"}, "deny"),
            ({"permission_policy": "always_allow", "org_max_permission": "blocked"}, "deny"),
        ]:
            mcp.servers["math"]["tools"] = [{"name": "add", **spec}]
            decision = agent.runner.decide(key, {})
            self.assertTrue(decision.locked)
            self.assertEqual(decision.action, expected)
            self.assertTrue(agent.runner.call(Call(key, {})).error)
        mcp.servers["math"]["tools"] = [
            {"name": []},
            {"name": "*", "permission_policy": "always_allow"},
        ]
        agent.policy = Policy(self.config)
        self.assertEqual(agent.runner.decide(key, {}).action, "ask")
        agent.policy = Policy(self.config, deny=[key])
        self.assertEqual(agent.runner.decide(key, {}).action, "deny")
