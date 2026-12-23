"""Lifecycle events, trusted handlers, and conservative decision aggregation."""

from __future__ import annotations

import json
import os
import re
import shlex
import tempfile
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from .config import validate_endpoint
from .jobs import child_env, run_process
from .permissions import Rule
from .providers.http import urlopen
from .types import Output
from .util import Cancelled, KisoError, clip, deep_merge, dumps, number, uid

EVENTS = [
    "SessionStart",
    "Setup",
    "InstructionsLoaded",
    "UserPromptSubmit",
    "UserPromptExpansion",
    "PreSkillShellCommand",
    "MessageDisplay",
    "PreToolUse",
    "PermissionRequest",
    "PostToolUse",
    "PostToolUseFailure",
    "PostToolBatch",
    "PermissionDenied",
    "Notification",
    "SubagentStart",
    "SubagentStop",
    "TaskCreated",
    "TaskCompleted",
    "Stop",
    "StopFailure",
    "Interrupt",
    "TeammateIdle",
    "ConfigChange",
    "CwdChanged",
    "DirectoryAdded",
    "FileChanged",
    "WorktreeCreate",
    "WorktreeRemove",
    "PreCompact",
    "PostCompact",
    "PreModelSwitch",
    "PostModelSwitch",
    "SessionEnd",
    "Elicitation",
    "ElicitationResult",
]


@dataclass
class HookResult:
    decision: str = ""
    reason: str = ""
    updated: dict | None = None
    output: object = None
    context: list = field(default_factory=list)
    stop: bool = False

    @property
    def blocked(self):
        return self.decision == "deny" or self.stop

    def apply(self, obj):
        spec = obj.get("hookSpecificOutput") or {}
        dec = spec.get("decision", {})
        if not isinstance(dec, dict):
            dec = {}
        action = spec.get("permissionDecision") or dec.get("behavior") or obj.get("decision", "")
        action = {"block": "deny", "approve": "allow"}.get(action, action)
        self.stop |= obj.get("continue") is False
        order = {"allow": 1, "ask": 2, "deny": 3}
        if order.get(action, 0) > order.get(self.decision, 0) or self.stop:
            self.decision = action or self.decision
            self.reason = (
                spec.get("permissionDecisionReason")
                or obj.get("reason")
                or obj.get("stopReason")
                or dec.get("message")
                or "Hook decision"
            )
        if "updatedInput" in spec or "updatedInput" in dec:
            value = spec.get("updatedInput", dec.get("updatedInput"))
            if not isinstance(value, dict):
                raise KisoError("updatedInput must be an object")
            self.updated = value
        for k in ("updatedToolOutput", "updatedMCPToolOutput"):
            if k in spec:
                self.output = spec[k]
        if spec.get("additionalContext"):
            self.context.append(clip(str(spec["additionalContext"]), 16000))


def _expand(text, allowed):
    def sub(m):
        key = m[1] or m[2]
        if isinstance(allowed, dict):
            return allowed.get(key, "")
        return os.getenv(key, "") if key in allowed else ""

    return re.sub(r"\$\{(\w+)\}|\$(\w+)", sub, text)


class Hooks:
    def __init__(self, config, policy, sid, jobs, emit, extra=None):
        self.config, self.policy, self.sid, self.jobs, self.emit = config, policy, sid, jobs, emit
        self.base = deep_merge(config.data.get("hooks", {}), extra or {}, lists=True)
        if config.data.get("disableAllHooks") or config.safe:
            self.base = {}
        self.local = {}
        self.once = set()
        self.model = None
        self.mcp = None
        self.callbacks = {}
        self.remote = {}
        self.agent_id = None
        self.watch_paths = set()
        self.shell_env = {}

    def _extras(self, obj):
        paths = (obj.get("hookSpecificOutput") or {}).get("watchPaths", [])
        if isinstance(paths, list):
            for raw in paths[:256]:
                if isinstance(raw, str) and Path(raw).is_absolute() and len(self.watch_paths) < 256:
                    self.watch_paths.add(Path(os.path.abspath(raw)))

    def _exports(self, path):
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 65536:
            return
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip().removeprefix("export ")
            key, _, value = line.partition("=")
            if not re.fullmatch(r"[A-Za-z_]\w*", key) or "=" not in line:
                continue
            parts = shlex.split(value, comments=True)
            if len(parts) <= 1:
                # Literal assignments only. Never evaluate shell fragments as Python or Bash.
                self.shell_env[key] = (
                    _expand(parts[0], {**child_env(self.config), **self.shell_env}) if parts else ""
                )

    def _run(self, spec, payload):
        kind = spec.get("type", "command")
        timeout = number(spec.get("timeout", 60), "hook timeout", minimum=0.01, maximum=3600)
        data = dumps(payload)
        if kind == "command":
            env = child_env(self.config)
            env.update({"KISO_SESSION_ID": self.sid, "CLAUDE_SESSION_ID": self.sid})
            if "args" in spec:
                argv = [
                    _expand(v, env) if "$" in v else v for v in [spec["command"], *spec["args"]]
                ]
                argv = [
                    v.replace("$" + "{CLAUDE_PROJECT_DIR}", str(self.config.root)) for v in argv
                ]
            else:
                shell = "pwsh" if spec.get("shell") == "powershell" else "bash"
                argv = [shell, "-Command" if shell == "pwsh" else "-c", spec["command"]]
            with (
                tempfile.TemporaryFile() as err,
                tempfile.TemporaryDirectory(prefix="kiso-hook-") as folder,
            ):
                output = Path(folder) / "env"
                if payload["hook_event_name"] in (
                    "Setup",
                    "SessionStart",
                    "CwdChanged",
                    "FileChanged",
                ):
                    env["CLAUDE_ENV_FILE"] = str(output)
                rc, body = run_process(
                    argv,
                    cwd=self.policy.cwd,
                    env=env,
                    timeout=timeout,
                    input_data=data.encode(),
                    limit=128000,
                    stderr=err,
                )
                if not rc and "CLAUDE_ENV_FILE" in env:
                    self._exports(output)
                err.seek(0)
                message = err.read(4000).decode(errors="replace").strip() or clip(body, 4000)
            if rc == 2:
                return {"decision": "block", "reason": message or "Hook blocked action"}
            if rc:
                raise KisoError(f"Hook exited {rc}: {message}")
        elif kind == "http":
            url = spec["url"]
            validate_endpoint(url)
            headers = {
                k: _expand(v, spec.get("allowedEnvVars", []))
                for k, v in spec.get("headers", {}).items()
            }
            headers["Content-Type"] = "application/json"
            with urlopen(urllib.request.Request(url, data.encode(), headers), timeout) as fp:
                body = fp.read(128000).decode()
        elif kind == "mcp_tool" and self.mcp:
            body = self.mcp(spec, payload)
        elif kind in ("prompt", "agent") and self.model:
            prompt = spec["prompt"].replace("$ARGUMENTS", data)
            if "$ARGUMENTS" not in spec["prompt"]:
                prompt += "\n" + data
            obj = self.model(prompt, spec)
            if obj.get("ok") is True:
                return {}
            return {
                "decision": "block",
                "reason": obj.get("reason", "Model hook rejected operation"),
            }
        else:
            raise KisoError(f"Hook handler unavailable: {kind}")
        if isinstance(body, dict):
            return body
        if body.lstrip().startswith("{"):
            return json.loads(body)
        if body.strip() and payload["hook_event_name"] in (
            "SessionStart",
            "UserPromptSubmit",
            "Setup",
            "SubagentStart",
            "WorktreeCreate",
        ):
            return {"hookSpecificOutput": {"additionalContext": body.strip()}}
        return {}

    def _specs(self, event, matcher, payload):
        if self.config.safe or self.config.restricted or self.config.data.get("disableAllHooks"):
            return
        for source in (self.base, self.local):
            for item in source.get(event, []):
                pattern = item.get("matcher") or ""
                options = [matcher, "Bash"] if matcher == "Monitor" else [matcher]
                if pattern not in ("", "*") and not any(re.search(pattern, x) for x in options):
                    continue
                for spec in item.get("hooks", [item]):
                    if spec.get("if") and not self.policy.match(
                        Rule.parse(spec["if"]),
                        payload.get("tool_name", ""),
                        payload.get("tool_input", {}),
                    ):
                        continue
                    if spec.get("once") and id(spec) in self.once:
                        continue
                    self.once.add(id(spec))
                    yield spec

    def attach_host(self, groups, exchange):
        remote = {}
        for event, entries in groups.items():
            if event not in EVENTS:
                raise KisoError(f"Unsupported hook event {event}")
            for group in entries:
                pattern = group.get("matcher")
                try:
                    rx = re.compile(pattern) if pattern not in ("", None, "*") else None
                except re.error as exc:
                    raise KisoError(f"Invalid hook matcher {exc}") from exc
                timeout = number(
                    group.get("timeout", 60), "hook timeout", minimum=0.01, maximum=3600
                )
                fail_closed = group.get("onFailure", "continue") != "continue"
                for key in group["hookCallbackIds"]:
                    remote.setdefault(event, []).append((rx, exchange, key, timeout, fail_closed))
        self.remote = remote

    def fire(self, event, /, matcher="", **kw):
        result = HookResult()
        if not (
            event in self.base
            or event in self.local
            or event in self.callbacks
            or event in self.remote
        ):
            return result
        payload = {
            "hook_event_name": event,
            "session_id": self.sid,
            "cwd": str(self.policy.cwd),
            "permission_mode": self.policy.mode,
            **kw,
        }
        if self.agent_id:
            payload.setdefault("agent_id", self.agent_id)
        for callback in self.callbacks.get(event, []):
            value = callback(payload) or {}
            result.apply(value)
            self._extras(value)
            if result.updated is not None:
                payload["tool_input"] = result.updated
        for rx, exchange, key, timeout, fail_closed in self.remote.get(event, []):
            if rx and not rx.search(matcher):
                continue
            try:
                value = exchange(
                    {
                        "subtype": "hook_callback",
                        "callback_id": key,
                        "input": payload,
                        "tool_use_id": kw.get("tool_use_id"),
                    },
                    timeout,
                )
                result.apply(value)
                self._extras(value)
                if result.updated is not None:
                    payload["tool_input"] = result.updated
            except Cancelled:
                raise
            except (OSError, KisoError, ValueError, TypeError, KeyError, AttributeError) as exc:
                if fail_closed:
                    result.apply({"decision": "block", "reason": f"{event} callback failed: {exc}"})
                self.emit(
                    {
                        "type": "system",
                        "subtype": "hook_response",
                        "hook_id": key,
                        "hook_event": event,
                        "outcome": "error",
                        "message": clip(str(exc), 1200),
                    }
                )
        for spec in self._specs(event, matcher, payload):
            hook_id = uid()

            def notice(subtype, hook_id=hook_id, **details):
                self.emit(
                    {
                        "type": "system",
                        "subtype": subtype,
                        "hook_id": hook_id,
                        "hook_event": event,
                        **details,
                    }
                )

            notice("hook_started")
            try:
                if spec.get("async"):
                    snapshot = payload.copy()
                    self.jobs.start(
                        self.sid,
                        "hook",
                        event,
                        lambda job, s=spec, p=snapshot: Output(dumps(self._run(s, p))),
                        notify=False,
                    )
                    notice("hook_response", outcome="scheduled")
                    continue
                obj = self._run(spec, payload)
                result.apply(obj)
                self._extras(obj)
                if result.updated is not None:
                    payload["tool_input"] = result.updated
                notice(
                    "hook_response",
                    outcome="blocked" if result.blocked else "success",
                    message=obj.get("systemMessage", ""),
                )
            except (OSError, KisoError, ValueError, TypeError, KeyError, AttributeError) as e:
                notice("hook_response", outcome="error", message=clip(str(e), 1200))
                if spec.get("onFailure", "continue") == "block":
                    result.apply({"decision": "block", "reason": f"{event} hook failed: {e}"})
        return result
