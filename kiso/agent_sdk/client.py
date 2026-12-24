"""A familiar async Agent SDK-style client. Everything runs inside this process."""

from __future__ import annotations

import asyncio
import concurrent.futures
import inspect
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, is_dataclass
from pathlib import Path

from ..cli import make_options, open_agent, parser
from ..config import Config
from ..io import user_content
from ..mcp import MCP, _name
from ..schema import check_schema
from ..types import Output, Tool
from ..util import Cancelled, Denied, KisoError, load_json, safe_name
from .models import (
    ClaudeAgentOptions,
    HookMatcher,
    PermissionResultAllow,
    PermissionResultDeny,
    ResultMessage,
    ToolPermissionContext,
    decode,
)


@dataclass
class SdkMcpTool:
    name: str
    description: str
    input_schema: dict
    handler: Callable
    annotations: dict | None = None


def tool(name, description, input_schema, annotations=None):
    """Decorate a sync or async MCP tool accepting one argument dictionary."""
    safe_name(name, "tool name")
    if hasattr(input_schema, "model_json_schema"):
        input_schema = input_schema.model_json_schema()
    if not isinstance(input_schema, dict):
        raise KisoError("Expected JSON schema or a mapping of names to types")
    if all(isinstance(v, type) for v in input_schema.values()):
        types = {
            str: "string",
            int: "integer",
            bool: "boolean",
            float: "number",
            list: "array",
            dict: "object",
        }
        input_schema = {
            "type": "object",
            "required": list(input_schema),
            "additionalProperties": False,
            "properties": {k: {"type": types[v]} for k, v in input_schema.items()},
        }
    check_schema(input_schema)

    def wrap(fn):
        return SdkMcpTool(name, description, input_schema, fn, annotations)

    return wrap


def create_sdk_mcp_server(name, version="1.0.0", tools=None):
    return {"type": "sdk", "name": safe_name(name), "version": version, "tools": list(tools or [])}


def _prompt(value):
    if value is None or isinstance(value, str):
        return value, None, None
    if value.get("type") == "preset" and value.get("preset") == "claude_code":
        return None, value.get("append"), None
    if value.get("type") == "custom":
        return value.get("text", value.get("prompt")), value.get("append"), None
    if value.get("type") == "file":
        return None, value.get("append"), Path(value["path"])
    raise KisoError("Unsupported system prompt. Use a string, preset, custom or file.")


def _settings(o):
    ns = parser().parse_args([])
    extra = {
        "max-tokens",
        "tuning",
        "auto-route",
        "research-model",
        "implementation-model",
        "review-model",
        "history-policy",
        "verify",
        "verify-command",
        "fix-attempts",
        "no-stream",
        "no-session-persistence",
        "tool-format",
        "strip-thinking",
        "temperature",
        "context-window",
        "timeout",
        "retries",
        "safe-mode",
        "local-models-only",
        "bare",
        "sandbox",
        "max-depth",
        "prices",
        "output-style",
        "name",
        "autocompact",
        "disable-slash-commands",
    }
    for k, v in o.extra_args.items():
        if k not in extra:
            raise KisoError("Unsupported SDK extra_args key: " + k)
        setattr(ns, k.replace("-", "_"), v if v is not None else True)
    sources = ["user", "project", "local"] if o.setting_sources is None else o.setting_sources
    c = Config.load(
        o.cwd,
        home=o.home or o.env.get("KISO_HOME"),
        settings=o.settings,
        trust=o.trust_project,
        sources=sources,
        safe=ns.safe_mode,
        restricted=o.restricted,
        local_models_only=o.local_models_only or ns.local_models_only,
        env_file=o.env_file,
        bare=ns.bare,
    )
    c.environment = dict(o.env)
    if o.sandbox is not None:
        c.data["sandbox"] = dict(o.sandbox)
    if ns.sandbox:
        c.data.setdefault("sandbox", {})["enabled"] = True
    ns.backend, ns.model, ns.base_url, ns.api_key_env = (
        o.backend,
        o.model,
        o.base_url,
        o.api_key_env,
    )
    ns.betas = o.betas
    ns.fallback_model = [o.fallback_model] if o.fallback_model else []
    ns.plan_model = o.plan_model
    ns.plan_mode_instructions = o.plan_mode_instructions
    ns.system_prompt, ns.append_system_prompt, ns.system_prompt_file = _prompt(o.system_prompt)
    if isinstance(o.tools, dict):
        if o.tools.get("type") != "preset" or o.tools.get("preset") != "claude_code":
            raise KisoError("Unknown tool preset")
    else:
        ns.tools = o.tools
    ns.allow, ns.deny, ns.add_dir = o.allowed_tools, o.disallowed_tools, o.add_dirs
    ns.require_tools = o.required_tools
    ns.permission_mode, ns.permission_prompt_tool = o.permission_mode, o.permission_prompt_tool_name
    ns.max_turns, ns.max_budget_usd, ns.effort = o.max_turns, o.max_budget_usd, o.effort
    ns.latest, ns.resume, ns.session_id, ns.fork_session = (
        o.continue_conversation,
        o.resume,
        o.session_id,
        o.fork_session,
    )
    ns.no_session_persistence = ns.no_session_persistence or not o.persist
    ns.agent = o.agent
    ns.agents = {
        k: {
            name: value
            for name, value in (asdict(v) if is_dataclass(v) else v).items()
            if value is not None
        }
        for k, v in (o.agents or {}).items()
    }
    from ..extensions import local_plugins

    ns.plugin_dir = []
    for path, skip in local_plugins(o.plugins):
        (ns.plugin_dir_no_mcp if skip else ns.plugin_dir).append(path)
    ns.strict_mcp_config = o.strict_mcp_config
    servers = o.mcp_servers
    if isinstance(servers, (str, Path)):
        servers = load_json(servers)
    if "mcpServers" in servers:
        servers = servers["mcpServers"]
    local = {k: v for k, v in servers.items() if v.get("type") == "sdk"}
    ns.mcp_config = [{"mcpServers": {k: v for k, v in servers.items() if k not in local}}]
    ns.include_partial_messages = o.include_partial_messages
    ns.forward_subagent_text = o.forward_subagent_text
    if o.output_format:
        if o.output_format.get("type") != "json_schema":
            raise KisoError("output_format requires type=json_schema and schema")
        ns.json_schema = o.output_format["schema"]
    ns.exclude_dynamic_system_prompt_sections = o.exclude_dynamic_sections
    if o.system_prompt_snapshot is not None:
        ns.system_prompt_snapshot = o.system_prompt_snapshot
    opts = make_options(c, ns)
    if o.skills is not None and o.skills != "all":
        if not isinstance(o.skills, list) or not all(isinstance(s, str) for s in o.skills):
            raise KisoError("skills must be 'all' or a list of skill names")
        opts.skills = o.skills
    return c, ns, opts, local


class ClaudeSDKClient:
    """Queue prompts and consume typed events. Use as an async context manager."""

    def __init__(self, options=None, transport=None):
        if transport is not None:
            raise KisoError("Kiso runs in-process. Pass a custom provider in ClaudeAgentOptions.")
        self.options = options or ClaudeAgentOptions()
        self.agent = None
        self._info = None
        self._manager = None
        self._pending = set()
        self._reading = set()
        self._local = {}
        self._disabled = set()
        self._done = False

    async def __aenter__(self):
        await self.connect()
        return self

    async def __aexit__(self, *exc):
        await self.disconnect()

    def _wait(self, value, timeout=None):
        if not inspect.isawaitable(value):
            return value

        async def run():
            return await asyncio.wait_for(value, timeout)

        job = asyncio.run_coroutine_threadsafe(run(), self._loop)
        while True:
            try:
                return job.result(0.1)
            except concurrent.futures.TimeoutError:
                if job.done():
                    return job.result()
                if self.agent.cancel.is_set():
                    job.cancel()
                    raise Cancelled("Interrupted during callback")

    def _approval(self, name, inputs, context):
        ctx = ToolPermissionContext(
            tool_use_id=context.get("tool_use_id"),
            decision_reason=context.get("reason"),
            signal=self.agent.cancel,
            description=context.get("diff"),
            display_name=name,
        )
        answer = self._wait(self.options.can_use_tool(name, inputs, ctx))
        if isinstance(answer, PermissionResultAllow):
            if answer.updated_permissions:
                raise Denied("Use a session policy to update permissions")
            return {"behavior": answer.behavior, "updatedInput": answer.updated_input}
        if isinstance(answer, PermissionResultDeny):
            if answer.interrupt:
                self.agent.interrupt()
                raise Cancelled(answer.message or "Permission denied")
            if answer.message:
                raise Denied(answer.message)
            return False
        return answer

    def _ask(self, questions):
        if self.options.ask_user:
            return self._wait(self.options.ask_user(questions))
        answer = self._approval("AskUserQuestion", {"questions": questions}, {})
        if isinstance(answer, dict) and answer.get("behavior") == "allow":
            return (answer.get("updatedInput") or {}).get("answers", {})
        raise Denied("No answer to question")

    def _hook(self, group, fn):
        def invoke(data):
            name = (
                data.get("tool_name")
                or data.get("agent_type")
                or data.get("source")
                or data.get("trigger", "")
            )
            if group.matcher not in ("*", None, "") and not re.search(group.matcher, name):
                return {}
            try:
                return self._wait(
                    fn(data, data.get("tool_use_id"), {"signal": self.agent.cancel}),
                    group.timeout or 60,
                )
            except Cancelled:
                raise
            except Exception as exc:  # noqa: BLE001 - User hook exceptions follow its on_failure policy.
                if group.on_failure == "block":
                    return {"decision": "block", "reason": str(exc)}
                if self.options.stderr:
                    self.options.stderr(str(exc))
                return {}

        return invoke

    def _register(self, server, spec):
        safe_name(server, "server name")
        if server in self.agent.mcp.servers:
            raise KisoError("Duplicate MCP server " + server)
        for entry in spec["tools"]:
            name = _name(f"mcp__{server}__{entry.name}")

            def invoke(args, handler=entry.handler):
                if server in self._disabled:
                    raise Denied(f"MCP server {server} was disabled")
                try:
                    data = self._wait(handler(args))
                    if isinstance(data, dict) and (
                        "content" in data or "structuredContent" in data
                    ):
                        return MCP.parse_output(data)
                    return data
                except Cancelled:
                    raise
                except Exception as exc:  # noqa: BLE001 - Return SDK callback failures to the tool caller.
                    return Output(str(exc), True)

            self.agent.runner.register(
                Tool(name, entry.description, entry.input_schema), invoke, local_mcp=True
            )

    def _receive(self, event):
        if event.get("subtype") == "init":
            self._info = event
        if event.get("subtype", "").startswith("hook_") and not self.options.include_hook_events:
            return
        if event.get("subtype") == "warning" and self.options.stderr:
            self.options.stderr(event["message"])
        self._loop.call_soon_threadsafe(self._events.put_nowait, decode(event))

    async def connect(self, prompt=None):
        if self.agent is not None:
            raise KisoError("Client already connected")
        self._loop = asyncio.get_running_loop()
        self._events = asyncio.Queue()
        self._write = asyncio.Lock()
        self._done = False
        o = self.options
        cfg, ns, opts, self._local = _settings(o)
        self._disabled.clear()
        if cfg.safe or cfg.restricted:
            self._local = {}
        self._manager = open_agent(
            cfg,
            ns,
            opts,
            provider=o.provider,
            emit=self._receive,
            approve=self._approval if o.can_use_tool else None,
            ask=self._ask if o.ask_user or o.can_use_tool else None,
        )
        self.agent = await asyncio.to_thread(self._manager.__enter__)
        try:
            a = self.agent
            if o.thinking is not None or o.max_thinking_tokens:
                r = a.engine.route
                if a.engine.custom:
                    raise KisoError("Set thinking options on the custom provider")
                a.engine.switch(
                    r.change(
                        options={
                            **r.options,
                            "thinking": o.thinking
                            or {"type": "enabled", "budget_tokens": o.max_thinking_tokens},
                        }
                    )
                )
            for key, groups in (o.hooks or {}).items():
                for group in groups:
                    if isinstance(group, dict):
                        group = HookMatcher(**group)
                    for fn in group.hooks:
                        a.on(key, self._hook(group, fn))
            for name, server in self._local.items():
                self._register(name, server)
                if server.get("disabled"):
                    self._toggle_local(name, False)
            self._initial_route = a.engine.route
            self._initial_provider = a.engine.provider if a.engine.custom else None
            await asyncio.to_thread(a.start)
            if prompt is not None:
                await self.query(prompt)
        except BaseException:
            await self.disconnect()
            raise

    async def query(self, prompt, session_id="default"):
        if not self.agent or self._done:
            raise KisoError("Use connect() or async with before query()")
        if session_id not in ("default", self.agent.sid):
            raise KisoError("Use options.resume to select a session")

        queued = asyncio.Event()

        async def submit(text, media=None):
            async with self._write:
                if not self._done:
                    await asyncio.to_thread(self.agent.query, text, media=media)

        async def run():
            try:
                queued.set()
                if isinstance(prompt, str):
                    await submit(prompt)
                    return
                iterator = aiter(prompt)
                while not self._done:
                    # An idle input iterator must not block controls between turns.
                    current = asyncio.current_task()
                    self._reading.add(current)
                    try:
                        item = await anext(iterator)
                    except StopAsyncIteration:
                        break
                    finally:
                        self._reading.discard(current)
                    await submit(*user_content(item))
            except Exception as exc:  # noqa: BLE001 - Propagate the exception to the async consumer.
                self._events.put_nowait(exc)

        task = asyncio.create_task(run())
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)
        # Queue a string prompt on the write lock before a subsequent set_model.
        await queued.wait()

    async def receive_messages(self):
        if self.agent is None:
            raise KisoError("Client is disconnected")
        while (item := await self._events.get()) is not None:
            if isinstance(item, Exception):
                raise item
            yield item

    async def receive_response(self):
        async for item in self.receive_messages():
            yield item
            if isinstance(item, ResultMessage):
                return

    async def interrupt(self):
        if self.agent:
            self.agent.interrupt()

    async def set_permission_mode(self, mode):
        async with self._write:
            await asyncio.to_thread(self.agent.change_mode, mode)

    async def set_model(self, model=None):
        async with self._write:
            if model is None:
                await asyncio.to_thread(
                    self.agent.switch_provider, self._initial_route, self._initial_provider
                )
            else:
                await asyncio.to_thread(self.agent.switch_model, model)

    async def get_server_info(self):
        return self._info

    async def get_context_usage(self):
        return await asyncio.to_thread(self.agent.engine.sdk_context)

    async def get_mcp_status(self):
        data = self.agent.mcp.sdk_status()["mcpServers"]
        data.extend(
            {
                "name": k,
                "status": "disabled" if k in self._disabled else "connected",
                "tools": []
                if k in self._disabled
                else [{"name": e.name, "description": e.description} for e in s["tools"]],
            }
            for k, s in self._local.items()
        )
        return {"mcpServers": data}

    async def reconnect_mcp_server(self, server_name):
        await self.toggle_mcp_server(server_name, True)

    def _toggle_local(self, server, enabled):
        if not isinstance(enabled, bool):
            raise KisoError("MCP enabled must be a boolean")
        spec = self._local[server]
        if enabled:
            if server in self._disabled:
                self._register(server, spec)
                self._disabled.remove(server)
        else:
            self._disabled.add(server)
            runner = self.agent.runner
            for entry in spec["tools"]:
                key = _name(f"mcp__{server}__{entry.name}")
                runner.custom.pop(key, None)
                runner.deferred.pop(key, None)
                runner.loaded.discard(key)

    async def toggle_mcp_server(self, server_name, enabled):
        async with self._write:
            if server_name in self._local:
                return self._toggle_local(server_name, enabled)
            await asyncio.to_thread(self.agent.mcp.toggle, server_name, enabled)

    async def stop_task(self, task_id):
        return await asyncio.to_thread(self.agent.jobs.stop, self.agent.sid, task_id)

    async def rewind_files(self, user_message_id):
        async with self._write:
            if not self.options.enable_file_checkpointing:
                raise KisoError("File checkpointing disabled")
            cp = self.agent.store.checkpoint_for(self.agent.sid, user_message_id)
            return await asyncio.to_thread(self.agent.rewind, cp, conversation=False)

    async def disconnect(self):
        if self.agent is None:
            return
        self._done = True
        if self._pending:
            await self.interrupt()
            for task in list(self._reading):
                task.cancel()
            await asyncio.gather(*list(self._pending), return_exceptions=True)
        try:
            await asyncio.to_thread(self._manager.__exit__, None, None, None)
        finally:
            self._events.put_nowait(None)
            self.agent = None


async def query(*, prompt, options=None, transport=None):
    """Stream typed messages to the caller for a single prompt or async iterable."""
    async with ClaudeSDKClient(options, transport) as client:
        if isinstance(prompt, str):
            await client.query(prompt)
            async for msg in client.receive_response():
                yield msg
        else:
            async for item in prompt:

                async def one(value):
                    yield value

                await client.query(one(item))
                async for msg in client.receive_response():
                    yield msg
