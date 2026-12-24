"""In-process compatibility examples, including callbacks, MCP and session helpers."""

import asyncio
import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kiso import Call, Reply
from kiso.agent_sdk import (
    AgentDefinition,
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    HookMatcher,
    PermissionResultAllow,
    PermissionResultDeny,
    ResultMessage,
    StreamEvent,
    SystemMessage,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
    create_sdk_mcp_server,
    fork_session,
    get_session_info,
    get_session_messages,
    list_sessions,
    query,
    rename_session,
    tag_session,
    tool,
)
from kiso.providers import Script
from kiso.util import KisoError


class Client(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        try:
            left, right = socket.socketpair()
            with left, right:
                left.send(b"x")
        except PermissionError:
            raise unittest.SkipTest("Cross-thread asyncio notifications disabled")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.cwd = self.path / "project"
        self.cwd.mkdir()
        self.home = self.path / "state"
        self.options = ClaudeAgentOptions(cwd=self.cwd, home=self.home, backend="demo", tools=[])

    async def test_query_typed(self):
        self.options.include_partial_messages = True
        messages = [m async for m in query(prompt="test", options=self.options)]
        self.assertIsInstance(messages[0], SystemMessage)
        self.assertEqual(messages[0].subtype, "init")
        self.assertTrue(any(isinstance(m, StreamEvent) for m in messages))
        self.assertIsInstance(messages[-1], ResultMessage)
        self.assertFalse(messages[-1].is_error)
        self.assertIsNone(messages[-1].verification)
        assistant = next(m for m in messages if isinstance(m, AssistantMessage))
        self.assertIsInstance(assistant.content[0], TextBlock)
        self.assertEqual(assistant.content[0].text, messages[-1].result)
        self.assertIsNotNone(assistant.message_id)

    @unittest.skipUnless(os.name == "posix", "requires a POSIX shell")
    async def test_typed_verification_result(self):
        self.options.tools = ["Bash"]
        self.options.permission_mode = "dontAsk"
        self.options.allowed_tools = ["Bash(python3 -BS check.py)"]
        self.options.extra_args = {"verify-command": "python3 -BS check.py", "fix-attempts": 0}
        async with ClaudeSDKClient(self.options) as client:
            for code in (1, 0):
                (self.cwd / "check.py").write_text(f"raise SystemExit({code})")
                await client.query("/verify")
                events = [msg async for msg in client.receive_response()]
                result = events[-1]
                self.assertIsInstance(result, ResultMessage)
                self.assertEqual(result.num_turns, 0)
                self.assertEqual(result.is_error, code != 0, result.result)
                self.assertEqual(result.model, "kiso:verification")
                self.assertFalse(result.model_usage)
                if not code:
                    report = next(m for m in events if isinstance(m, AssistantMessage))
                    self.assertEqual(report.model, "kiso:verification")
                    self.assertIsNotNone(report.message_id)
                    self.assertIsNone(report.usage)
                self.assertEqual(result.verification["exit_code"], code)
                self.assertEqual(result.verification["attempts"][0]["exit_code"], code)

    async def test_multi_turn_and_history(self):
        async with ClaudeSDKClient(self.options) as client:
            await client.query("first")
            one = [m async for m in client.receive_response()]
            await client.set_model("demo:other")
            await client.set_permission_mode("plan")
            await client.query("second")
            two = [m async for m in client.receive_response()]
            self.assertEqual(one[-1].session_id, two[-1].session_id)
            self.assertEqual(two[-1].model, "demo:other")
            self.assertEqual((await client.get_context_usage())["messages"], 4)
            self.assertEqual((await client.get_server_info())["session_id"], one[-1].session_id)
        sid = one[-1].session_id
        rename_session(sid, "Development", home=self.home)
        tag_session(sid, "QA", home=self.home)
        info = get_session_info(sid, home=self.home)
        self.assertEqual(info.tag, "QA")
        self.assertEqual(info.summary, "Development")
        self.assertEqual(info.first_prompt, "first")
        history = get_session_messages(sid, self.cwd, home=self.home)
        self.assertEqual(len(history), 4)
        self.assertEqual(get_session_messages(sid, limit=1, offset=1, home=self.home), [history[1]])
        self.assertEqual(get_session_info(sid, self.path, home=self.home), None)
        branch = fork_session(sid, self.cwd, up_to_message_id=history[1].uuid, home=self.home)
        self.assertEqual(len(get_session_messages(branch.session_id, home=self.home)), 2)
        self.assertEqual(len(list_sessions(self.cwd, home=self.home)), 2)
        self.assertEqual(len(list_sessions(self.cwd, limit=1, offset=1, home=self.home)), 1)
        self.assertEqual(len(get_session_messages(sid, home=self.home)), 4)
        with self.assertRaises(ValueError):
            fork_session(sid, up_to_message_id="missing", home=self.home)

    async def test_local_model_limit_in_client(self):
        self.options.local_models_only = True
        with patch.dict(os.environ, {"PATH": os.defpath}, clear=True):
            async with ClaudeSDKClient(self.options) as client:
                with self.assertRaisesRegex(KisoError, "Local models only"):
                    await client.set_model("openai:remote")
                self.assertEqual((await client.get_context_usage())["model"], "demo:demo")
                await client.set_model("ollama:local")
                self.assertEqual((await client.get_context_usage())["model"], "ollama:local")
                await client.set_model(None)
                await client.query("restored")
                self.assertIn("restored", [m async for m in client.receive_response()][-1].result)

    async def test_model_reset_restores_custom_provider(self):
        original = Script(["custom 1", "custom 2"])
        self.options.provider = original
        async with ClaudeSDKClient(self.options) as client:
            await client.query("first")
            self.assertEqual([m async for m in client.receive_response()][-1].result, "custom 1")
            await client.set_model("demo:temporary")
            await client.query("middle")
            self.assertIn("offline demo", [m async for m in client.receive_response()][-1].result)
            await client.set_model(None)
            await client.query("last")
            final = [m async for m in client.receive_response()][-1]
            self.assertEqual(final.model, "demo:demo")
            self.assertEqual(final.result, "custom 2")
            self.assertEqual(len(original.requests[-1].messages), 5)

    async def test_permissions_and_hooks(self):
        policy = []
        log = []

        async def permit(name, args, context):
            self.assertIsNotNone(context.tool_use_id)
            self.assertIn("file", context.description)
            policy.append(name)
            return PermissionResultAllow(updated_input={**args, "content": "approved"})

        async def hook(payload, tool_id, context):
            log.append(payload["tool_name"])
            return {"hookSpecificOutput": {"additionalContext": "checked"}}

        o = self.options
        o.tools = None
        o.provider = Script(
            [Reply(calls=[Call("Write", {"file_path": "file", "content": "initial"})]), "done"]
        )
        o.can_use_tool = permit
        o.hooks = {"PreToolUse": [HookMatcher(matcher="Write", hooks=[hook])]}
        async with ClaudeSDKClient(o) as client:
            await client.query("write")
            messages = [m async for m in client.receive_response()]
            self.assertFalse(messages[-1].is_error)
            self.assertEqual((self.cwd / "file").read_text(), "approved")
            self.assertEqual(log, ["Write"])
            self.assertEqual(policy, ["Write"])
            self.assertIn("checked", o.provider.requests[-1].messages[-1].text)
            user = next(m for m in messages if isinstance(m, UserMessage))
            await client.rewind_files(user.uuid)
            self.assertFalse((self.cwd / "file").exists())

    async def test_sdk_mcp(self):
        @tool("sum", "Add integers", {"a": int, "b": int})
        async def add(args):
            await asyncio.sleep(0)
            return {"content": [{"type": "text", "text": str(args["a"] + args["b"])}]}

        o = self.options
        o.mcp_servers = {"calc": create_sdk_mcp_server(name="arithmetic", tools=[add])}
        o.allowed_tools = ["mcp__calc__sum"]
        o.tools = ["mcp__calc__sum"]
        o.provider = Script([Reply(calls=[Call("mcp__calc__sum", {"a": 1, "b": 2})]), "3"])
        async with ClaudeSDKClient(o) as client:
            self.assertEqual((await client.get_mcp_status())["mcpServers"][0]["name"], "calc")
            await client.toggle_mcp_server("calc", False)
            self.assertEqual((await client.get_mcp_status())["mcpServers"][0]["status"], "disabled")
            self.assertNotIn("mcp__calc__sum", client.agent.runner.available())
            await client.reconnect_mcp_server("calc")
            self.assertIn("mcp__calc__sum", client.agent.runner.available())
            await client.query("1+2")
            messages = [m async for m in client.receive_response()]
        blocks = [
            b
            for m in messages
            if isinstance(m, (UserMessage, AssistantMessage)) and isinstance(m.content, list)
            for b in m.content
        ]
        self.assertTrue(any(isinstance(b, ToolUseBlock) for b in blocks))
        self.assertEqual(next(b.content for b in blocks if isinstance(b, ToolResultBlock)), "3")
        self.assertEqual(messages[-1].result, "3")
        self.assertEqual(len(o.provider.requests[-1].tools), 1)

    async def test_denied_and_interrupt(self):
        o = self.options
        o.tools = None
        o.provider = Script([Reply(calls=[Call("Bash", {"command": "echo foo"})])])
        o.can_use_tool = lambda *_: PermissionResultDeny(interrupt=True)
        messages = [m async for m in query(prompt="do", options=o)]
        self.assertTrue(messages[-1].is_error)
        self.assertEqual(messages[-1].subtype, "interrupted")

    async def test_multi_input(self):
        async def source():
            for text in ("one", "two"):
                yield {"type": "user", "message": {"role": "user", "content": text}}

        results = [
            m
            async for m in query(prompt=source(), options=self.options)
            if isinstance(m, ResultMessage)
        ]
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0].session_id, results[1].session_id)
        self.assertTrue(results[-1].result.endswith("two"))

    async def test_model_updates_respect_prompt_order(self):
        async with ClaudeSDKClient(self.options) as client:
            await client.set_model("demo:first")
            await client.query("first")
            await client.set_model("demo:second")
            await client.query("second")
            old = [m async for m in client.receive_response()][-1]
            new = [m async for m in client.receive_response()][-1]
            self.assertEqual((old.model, new.model), ("demo:first", "demo:second"))
            self.assertEqual(old.session_id, new.session_id)

    async def test_model_change_between_inputs(self):
        ask_again = asyncio.Event()
        waiting = asyncio.Event()

        async def source():
            yield {"type": "user", "content": "one"}
            waiting.set()
            await ask_again.wait()
            yield {"type": "user", "content": "two"}

        async with ClaudeSDKClient(self.options) as client:
            await client.query(source())
            first = [m async for m in client.receive_response()][-1]
            await asyncio.wait_for(waiting.wait(), 2)
            await asyncio.wait_for(client.set_model("demo:changed"), 2)
            ask_again.set()
            second = [m async for m in client.receive_response()][-1]
            self.assertEqual(first.session_id, second.session_id)
            self.assertNotEqual(first.model, second.model)
            self.assertEqual(second.model, "demo:changed")

    async def test_safe_mode_suppresses_local_mcp(self):
        self.options.mcp_servers = {"local": create_sdk_mcp_server(name="hidden")}
        self.options.extra_args = {"safe-mode": None}
        async with ClaudeSDKClient(self.options) as client:
            self.assertEqual((await client.get_mcp_status())["mcpServers"], [])

    async def test_environment_separation(self):
        self.options.backend = "openai"
        self.options.env = {"OPENAI_API_KEY": "isolated key"}
        self.options.provider = Script(["reply"])
        self.options.output_format = {"type": "json_schema", "schema": {"type": "string"}}
        self.options.agents = {"helper": AgentDefinition("helper", "investigate", tools=["Read"])}
        self.options.system_prompt = {"type": "preset", "preset": "claude_code", "append": "extra"}
        with patch.dict(os.environ, {"OPENAI_API_KEY": "process"}):
            async with ClaudeSDKClient(self.options) as client:
                self.assertEqual(client.agent.engine.route.key, "isolated key")
                self.assertEqual(os.environ["OPENAI_API_KEY"], "process")
                self.assertIn("helper", client.agent.extensions.agents)
                self.assertIn("extra", client.agent.system_prompt())
                self.assertEqual(client.agent.options.schema, {"type": "string"})

    async def test_invalid(self):
        with self.assertRaises(KisoError):
            ClaudeSDKClient(self.options, transport=object())
        with self.assertRaises(KisoError):
            await ClaudeSDKClient(self.options).query("test")
        self.options.extra_args = {"unknown": None}
        with self.assertRaises(KisoError):
            await ClaudeSDKClient(self.options).connect()

    async def test_close_awaiting_stream(self):
        ready = asyncio.Event()

        async def source():
            ready.set()
            await asyncio.Event().wait()
            yield {}

        client = ClaudeSDKClient(self.options)
        await client.connect(source())
        await asyncio.wait_for(ready.wait(), 1)
        await asyncio.wait_for(client.disconnect(), 1)
