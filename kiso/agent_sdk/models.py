"""Typed messages for an in-process, Agent SDK-style interface."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Literal

from ..types import Provider


@dataclass
class AgentDefinition:
    description: str
    prompt: str
    tools: list[str] | None = None
    disallowedTools: list[str] | None = None
    model: str | None = None
    skills: list[str] | None = None
    maxTurns: int | None = None
    background: bool | None = None
    effort: str | None = None
    permissionMode: str | None = None
    memory: str | None = None
    initialPrompt: str | None = None


@dataclass
class ToolPermissionContext:
    tool_use_id: str | None = None
    decision_reason: str | None = None
    description: str | None = None
    suggestions: list = field(default_factory=list)
    signal: Any = None
    agent_id: str | None = None
    blocked_path: str | None = None
    title: str | None = None
    display_name: str | None = None


@dataclass
class PermissionResultAllow:
    behavior: str = "allow"
    updated_input: dict | None = None
    updated_permissions: list | None = None


@dataclass
class PermissionResultDeny:
    behavior: str = "deny"
    message: str = ""
    interrupt: bool = False


@dataclass
class HookMatcher:
    matcher: str | None = None
    hooks: list[Callable] = field(default_factory=list)
    timeout: float | None = None
    on_failure: str | None = None


@dataclass
class ClaudeAgentOptions:
    """Common SDK options plus backend, home and provider for Kiso."""

    cwd: str | Path | None = None
    home: str | Path | None = None
    settings: dict | str | Path | None = None
    setting_sources: list[str] | None = None
    agent: str | None = None
    agents: dict[str, AgentDefinition | dict] | None = None
    model: str | None = None
    backend: str | None = None
    base_url: str | None = None
    api_key_env: str | None = None
    provider: Provider | None = field(default=None, repr=False)
    fallback_model: str | None = None
    plan_model: str | None = None
    plan_mode_instructions: str | None = None
    tools: list[str] | dict | None = None
    skills: list[str] | str | None = None
    exclude_dynamic_sections: bool = False
    system_prompt_snapshot: str | None = None
    allowed_tools: list[str] = field(default_factory=list)
    disallowed_tools: list[str] = field(default_factory=list)
    required_tools: list[str] = field(default_factory=list)
    permission_mode: str | None = None
    permission_prompt_tool_name: str | None = None
    can_use_tool: Callable | None = None
    ask_user: Callable | None = None
    add_dirs: list[str | Path] = field(default_factory=list)
    mcp_servers: dict | str | Path = field(default_factory=dict)
    strict_mcp_config: bool = False
    plugins: list[dict] = field(default_factory=list)
    system_prompt: dict | str | None = None
    hooks: dict[str, list[HookMatcher]] | None = None
    env: dict[str, str] = field(default_factory=dict, repr=False)
    max_turns: int | None = None
    max_budget_usd: float | None = None
    output_format: dict | None = None
    effort: str | None = None
    betas: list[str] = field(default_factory=list)
    thinking: dict | None = None
    max_thinking_tokens: int | None = None
    include_partial_messages: bool = False
    include_hook_events: bool = False
    forward_subagent_text: bool = False
    continue_conversation: bool = False
    resume: str | None = None
    session_id: str | None = None
    fork_session: bool = False
    persist: bool = True
    trust_project: bool = False
    enable_file_checkpointing: bool = True
    sandbox: dict | None = None
    restricted: bool = False
    local_models_only: bool = False
    extra_args: dict[str, str | None] = field(default_factory=dict)
    stderr: Callable | None = None
    env_file: str | Path | Literal[False] | None = None


@dataclass
class TextBlock:
    text: str


@dataclass
class ToolUseBlock:
    id: str
    name: str
    input: dict


@dataclass
class ToolResultBlock:
    tool_use_id: str
    content: Any = None
    is_error: bool | None = None


@dataclass
class MediaBlock:
    type: str
    source: dict


ContentBlock = TextBlock | ToolUseBlock | ToolResultBlock | MediaBlock


@dataclass
class UserMessage:
    content: str | list[ContentBlock]
    uuid: str | None = None
    parent_tool_use_id: str | None = None
    tool_use_result: dict | None = None


@dataclass
class AssistantMessage:
    content: list[ContentBlock]
    model: str
    parent_tool_use_id: str | None = None
    error: str | None = None
    usage: dict | None = None
    message_id: str | None = None
    stop_reason: str | None = None
    session_id: str | None = None
    uuid: str | None = None


@dataclass
class SystemMessage:
    subtype: str
    data: dict


@dataclass
class ResultMessage:
    subtype: str
    duration_ms: int
    duration_api_ms: int
    is_error: bool
    num_turns: int
    session_id: str
    result: str | None = None
    structured_output: Any = None
    total_cost_usd: float | None = None
    usage: dict | None = None
    model_usage: dict | None = None
    permission_denials: list | None = None
    tool_successes: dict[str, int] | None = None
    errors: list[str] | None = None
    stop_reason: str | None = None
    uuid: str | None = None
    model: str | None = None
    verification: dict | None = None


@dataclass
class StreamEvent:
    uuid: str
    session_id: str
    event: dict
    parent_tool_use_id: str | None = None


Message = UserMessage | AssistantMessage | SystemMessage | ResultMessage | StreamEvent


def _block(b):
    kind = b["type"]
    if kind == "text":
        return TextBlock(b["text"])
    if kind == "tool_use":
        return ToolUseBlock(b["id"], b["name"], b["input"])
    if kind == "tool_result":
        return ToolResultBlock(b["tool_use_id"], b["content"], b["is_error"])
    return MediaBlock(kind, b.get("source", {}))


def decode(event) -> Message:
    kind = event["type"]
    meta = {"uuid": event.get("uuid"), "parent_tool_use_id": event.get("parent_tool_use_id")}
    if kind in ("assistant", "user"):
        data = event["message"]
        blocks = [_block(b) for b in data["content"]]
        if kind == "assistant":
            return AssistantMessage(
                blocks,
                data["model"],
                usage=data.get("usage"),
                message_id=data.get("id"),
                stop_reason=data.get("stop_reason"),
                session_id=event["session_id"],
                **meta,
            )
        return UserMessage(
            blocks[0].text if len(blocks) == 1 and isinstance(blocks[0], TextBlock) else blocks,
            **meta,
        )
    if kind == "result":
        values = {f.name: event[f.name] for f in fields(ResultMessage) if f.name in event}
        return ResultMessage(
            **values,
            model_usage=event.get("modelUsage"),
            errors=[event["result"]] if event["is_error"] else None,
        )
    if kind == "stream_event":
        return StreamEvent(session_id=event["session_id"], event=event["event"], **meta)
    return SystemMessage(event.get("subtype", kind), event)
