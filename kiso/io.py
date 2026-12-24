"""Terminal, JSON and bidirectional NDJSON interfaces."""

from __future__ import annotations

import json
import queue
import sys
import threading
import time

from .types import Media
from .util import Cancelled, KisoError, clip, dumps, redact, terminal, uid


def resolve_answer(question, text):
    """Resolve numbered terminal choices while preserving free-form input."""
    choices = question.get("options", [])

    def resolve(value):
        value = value.strip()
        if value.isdecimal() and len(value) <= 4 and 1 <= int(value) <= len(choices):
            return choices[int(value) - 1]["label"]
        return value

    if question.get("multiSelect"):
        return [resolve(v) for v in text.split(",") if v.strip()]
    return resolve(text)


class Printer:
    def __init__(
        self,
        format="text",
        *,
        interactive=False,
        verbose=False,
        partial=False,
        replay=False,
        hook_events=False,
        debug=None,
        stream=None,
        stderr=None,
    ):
        self.format = format
        self.interactive = interactive
        self.verbose = verbose
        self.partial = partial
        self.replay = replay
        self.hook_events = hook_events
        self.stream = stream or sys.stdout
        self.stderr = stderr or sys.stderr
        self.debug = debug
        self.lock = threading.RLock()
        self.streaming = False
        self.focus = False
        self.color = self.interactive and self.stream.isatty()
        self.pending = []
        self.progress = None

    def _finish(self):
        if self.streaming:
            print(file=self.stream, flush=True)
            self.streaming = False

    def say(self, value="", *, error=False):
        with self.lock:
            self._finish()
            text = value if isinstance(value, str) else dumps(redact(value), True)
            print(terminal(text), file=self.stderr if error else self.stream, flush=True)

    def line(self, obj):
        with self.lock:
            print(dumps(obj), file=self.stream, flush=True)

    def diff(self, text):
        # The fullscreen renderer assigns its own colours after wrapping.
        if not self.color or self.progress or not isinstance(text, str):
            self.say(text)
            return
        with self.lock:
            self._finish()
            for line in terminal(text).splitlines():
                code = (
                    "36"
                    if line.startswith(("@@", "+++", "---"))
                    else ("32" if line.startswith("+") else "31" if line.startswith("-") else "")
                )
                print(f"\033[{code}m{line}\033[0m" if code else line, file=self.stream)
            self.stream.flush()

    def __call__(self, event):
        kind = event["type"]
        subtype = event.get("subtype", "")
        with self.lock:
            if self.debug:
                # Log metadata only, never prompt, tool output, headers or keys.
                record = {
                    k: v
                    for k, v in event.items()
                    if k
                    in {
                        "type",
                        "subtype",
                        "session_id",
                        "model",
                        "tool_name",
                        "duration_ms",
                        "status",
                        "is_error",
                        "num_turns",
                        "uuid",
                        "usage",
                    }
                }
                print(dumps({"at": time.time(), **record}), file=self.debug, flush=True)
            if self.format == "json":
                if kind == "result":
                    self.line(event)
                return
            if self.format == "stream-json":
                if kind == "stream_event" and not self.partial:
                    return
                if (
                    kind == "user"
                    and not self.replay
                    and not any(b["type"] == "tool_result" for b in event["message"]["content"])
                ):
                    return
                if subtype.startswith("hook_") and not self.hook_events:
                    return
                self.line(event)
                return
            if event.get("parent_tool_use_id") and not self.verbose:
                return
            if (
                self.progress
                and not event.get("parent_tool_use_id")
                and (kind == "tool_progress" or subtype == "verification")
            ):
                self.progress(event)
            if kind == "result":
                report = event.get("verification")
                local = report and (not event["num_turns"] or report.get("reported_by_harness"))
                if report and not event["is_error"] and not local:
                    self.say(report["summary"], error=not self.interactive)
                if event["is_error"]:
                    self.say(event["result"], error=True)
                elif not self.interactive or not self.partial or local:
                    self.say(event["result"])
                else:
                    self._finish()
            elif kind == "stream_event" and self.interactive:
                value = event["event"].get("delta", {}).get("text", "")
                if value:
                    print(terminal(value), end="", file=self.stream, flush=True)
                    self.streaming = True
            elif kind == "assistant" and self.interactive:
                self._finish()
                for b in event["message"]["content"]:
                    if b["type"] == "tool_use":
                        args = b["input"]
                        desc = next(
                            (
                                args[x]
                                for x in (
                                    "file_path",
                                    "command",
                                    "pattern",
                                    "description",
                                    "url",
                                    "skill",
                                )
                                if x in args
                            ),
                            "",
                        )
                        self.say(f"  → {b['name']}  {clip(str(desc), 130)}")
            elif kind == "user" and (self.interactive or self.verbose):
                for b in event["message"]["content"]:
                    if b["type"] != "tool_result":
                        continue
                    bad = b.get("is_error")
                    if bad or self.verbose:
                        body = b["content"] if isinstance(b["content"], str) else "[attachment]"
                        self.say("  " + clip(body, 2000 if self.verbose else 320), error=True)
            elif kind == "tool_progress" and self.verbose and not self.interactive:
                self.say(f"  {event['status']} {event['tool_name']}", error=True)
            elif (
                kind == "tool_progress"
                and self.interactive
                and not self.focus
                and event.get("details", {}).get("diff")
            ):
                self.diff(clip(event["details"]["diff"], 1800))
            elif (
                kind == "system"
                and subtype == "verification"
                and (self.interactive or self.verbose)
            ):
                if event["status"] == "running":
                    self.say(
                        f"  検証 {event['attempt']} 回目  ·  {event['command']}",
                        error=not self.interactive,
                    )
                elif event["status"] == "failed":
                    self.say(event["summary"], error=True)
            elif (
                kind == "system"
                and subtype == "model_switch"
                and (self.interactive or self.verbose)
            ):
                self.say(
                    f"Model ({event['phase']}): {event['from']} → {event['model']}", error=True
                )
            elif kind == "system" and subtype in ("warning", "model_fallback", "compact_boundary"):
                self.say(
                    event.get("message", event.get("reason", event.get("compact_metadata", ""))),
                    error=True,
                )
            elif kind in ("notification", "artifact", "findings"):
                self.say(event, error=not self.interactive)
            elif subtype == "hook_response" and event.get("message"):
                self.say(event["message"], error=True)

    def approve(self, name, args, context):
        if not self.interactive or not sys.stdin.isatty():
            return False
        with self.lock:
            self.say(f"\nApproval requested · {name}  {context.get('reason', '')}")
            self.say(clip(context.get("diff") or dumps(redact(args), True), 6000))
            try:
                prompt = (
                    "この会話で送信を許可しますか？"
                    if name == "ShareHistory"
                    else "今回だけ許可しますか？"
                )
                return input(prompt + " [y/N] ").strip().casefold() in {"y", "yes", "はい"}
            except EOFError:
                return False

    def ask(self, questions):
        if not self.interactive:
            raise KisoError("Questions require interactive mode")
        result = {}
        with self.lock:
            for q in questions:
                self.say(q["question"])
                options = q.get("options", [])
                for i, opt in enumerate(options, 1):
                    self.say(f"  {i}. {opt['label']}  {opt.get('description', '')}")
                try:
                    value = input("› ")
                except EOFError:
                    raise KisoError("Question cancelled") from None

                result[q.get("header") or q["question"]] = resolve_answer(q, value)
        return result


def user_content(obj):
    if obj.get("type") != "user":
        raise KisoError("Expected a user message")
    value = obj.get("message", {}).get("content", obj.get("content"))
    if isinstance(value, str):
        return value, []
    text, media = [], []
    if not isinstance(value, list):
        raise KisoError("Invalid message content")
    for b in value:
        if b.get("type") == "text":
            text.append(b["text"])
        elif b.get("type") in ("image", "document"):
            src = b["source"]
            if src.get("type") != "base64" or len(src["data"]) > 12_000_000:
                raise KisoError("Only bounded base64 media are supported")
            media.append(Media(src["media_type"], src["data"]))
        else:
            raise KisoError("Unsupported input block")
    return "\n".join(text), media


class StreamHost:
    """Read control responses while the main worker is in an approval callback."""

    def __init__(self, agent, printer, source=None):
        self.a, self.printer = agent, printer
        self.source = source or sys.stdin
        self.pending = {}
        self.inbox = queue.Queue()
        self.closed = False
        self.startup = None
        self.lock = threading.Lock()
        self.initial_route = agent.engine.route
        self.initial_provider = agent.engine.provider if agent.engine.custom else None
        agent.mcp.sdk_exchange = self.exchange

    def request(self, name, args, context):
        try:
            answer = self.exchange(
                {
                    "subtype": "can_use_tool",
                    "tool_name": name,
                    "input": args,
                    "tool_use_id": context.get("tool_use_id"),
                    "description": context.get("reason", ""),
                }
            )
        except Cancelled:
            raise
        except KisoError:
            return False
        if answer.get("interrupt") is True:
            self.a.interrupt()
            raise Cancelled(answer.get("message") or "Permission declined")
        return answer

    def exchange(self, request, timeout=None):
        rid = uid()
        replies = queue.Queue(maxsize=1)
        deadline = time.monotonic() + timeout if timeout else None
        with self.lock:
            if self.closed:
                raise KisoError("SDK host disconnected")
            self.pending[rid] = replies
        try:
            self.printer.line({"type": "control_request", "request_id": rid, "request": request})
            while True:
                self.a.check_cancelled()
                try:
                    wait = min(0.1, max(0, deadline - time.monotonic())) if deadline else 0.1
                    result = replies.get(timeout=wait)
                except queue.Empty:
                    if self.closed:
                        raise KisoError("SDK host disconnected")
                    if deadline and time.monotonic() >= deadline:
                        self.printer.line({"type": "control_cancel_request", "request_id": rid})
                        raise KisoError("SDK request timed out")
                    continue
                if isinstance(result, KisoError):
                    raise result
                if not isinstance(result, dict):
                    raise KisoError("Invalid SDK response")
                return result
        finally:
            with self.lock:
                self.pending.pop(rid, None)

    def ask(self, questions):
        answer = self.request("AskUserQuestion", {"questions": questions}, {})
        if isinstance(answer, dict) and answer.get("behavior") == "allow":
            return answer.get("updatedInput", {}).get("answers", {})
        raise KisoError("Question declined")

    def _reader(self):
        try:
            for line in self.source:
                if not line.strip():
                    continue
                obj = json.loads(line)
                if not isinstance(obj, dict):
                    raise KisoError("Expected JSON object per line")
                if obj.get("type") == "control_response":
                    body = obj["response"]
                    with self.lock:
                        dest = self.pending.get(body["request_id"])
                        if dest and dest.empty():
                            dest.put(
                                body.get("response", {})
                                if body.get("subtype") == "success"
                                else KisoError(str(body.get("error", "SDK callback failed")))
                            )
                elif (
                    obj.get("type") == "control_request"
                    and obj.get("request", {}).get("subtype") == "interrupt"
                ):
                    self.a.interrupt()
                    self._reply(obj, {})
                else:
                    self.inbox.put(obj)
        except (OSError, KisoError, ValueError, KeyError, TypeError, AttributeError) as e:
            self.inbox.put(KisoError(f"stream-json: {e}"))
        finally:
            self.closed = True
            self.inbox.put(None)

    def _reply(self, obj, value, error=False):
        inner = {
            "request_id": obj["request_id"],
            "subtype": "error" if error else "success",
            "error" if error else "response": value,
        }
        self.printer.line({"type": "control_response", "response": inner})

    def _initialize(self, req):
        a = self.a
        if a.started:
            raise KisoError("Session is already initialized")
        applied = {}
        for key, response in (
            ("settings", "settings_applied"),
            ("mcpServers", "mcp_servers_applied"),
            ("plugins", "plugins_applied"),
        ):
            if key in req:
                if not self.startup or self.startup["request"] is not req:
                    if req[key] or key == "settings":
                        raise KisoError(f"Launch with --await-initialize to supply {key}")
                else:
                    applied[response] = True
        if req.get("hooks"):
            a.hooks.attach_host(req["hooks"], self.exchange)
        if req.get("jsonSchema") is not None:
            from .schema import check_schema

            check_schema(req["jsonSchema"])
            a.options.schema = req["jsonSchema"]
        if req.get("systemPrompt") is not None:
            system = req["systemPrompt"]
            if isinstance(system, list) and all(isinstance(p, str) for p in system):
                system = "\n\n".join(system)
            if not isinstance(system, str):
                raise KisoError("Expected systemPrompt text")
            a.options.system = system
        if isinstance(req.get("appendSystemPrompt"), str):
            a.options.append_system = req["appendSystemPrompt"]
        if "planModeInstructions" in req:
            if not isinstance(req["planModeInstructions"], str):
                raise KisoError("Expected planModeInstructions text")
            a.options.plan_instructions = req["planModeInstructions"]
        if "sdkMcpServers" in req:
            a.mcp.declare_sdk(req["sdkMcpServers"], req.get("sdkMcpServerConfigs", {}))
        if req.get("agents"):
            a.options.agents = {**a.options.agents, **req["agents"]}
            a.extensions.agent_config = a.options.agents
            a.extensions.refresh_documents()
        if "skills" in req:
            skills = req["skills"]
            if not isinstance(skills, list) or not all(isinstance(s, str) for s in skills):
                raise KisoError("Expected a list of skills")
            a.options.skills = a.extensions.enabled_skills = skills
        if "systemPromptSnapshot" in req:
            a.options.prompt_snapshot = req["systemPromptSnapshot"] in (True, "on")
        if "excludeDynamicSections" in req:
            a.options.separate_context = bool(req["excludeDynamicSections"])
        if "forwardSubagentText" in req:
            a.options.forward_subagents = bool(req["forwardSubagentText"])
        a.start()
        model = a.engine.route.name

        return {
            **applied,
            "commands": self._commands(),
            "models": [
                {"value": model, "displayName": model, "description": a.engine.route.backend}
            ],
            "agents": self._agents(),
            "hook_on_failure_supported": True,
            "output_style": a.options.style,
            "available_output_styles": list(a.extensions.styles),
        }

    def _commands(self):
        return [
            {
                "name": name,
                "description": doc.description,
                "argumentHint": str(doc.meta.get("argument-hint", "")),
            }
            for name, doc in self.a.extensions.available(manual=True).items()
        ]

    def _agents(self):
        return [
            {"name": name, "description": doc.meta.get("description", "")}
            for name, doc in self.a.extensions.agents.items()
        ]

    def _control(self, obj):
        if not isinstance(obj.get("request_id"), str) or not isinstance(obj.get("request"), dict):
            raise KisoError("Malformed SDK control request")
        req = obj["request"]
        action = req.get("subtype")
        try:
            data = {}
            if action == "initialize":
                data = self._initialize(req)
            elif action == "set_model":
                if req.get("model") is None or req["model"] == "default" and not req.get("literal"):
                    self.a.switch_provider(self.initial_route, self.initial_provider)
                else:
                    self.a.switch_model(req["model"], literal=req.get("literal") is True)
            elif action == "set_permission_mode":
                self.a.change_mode(req["mode"])
                data = {"mode": self.a.policy.mode}
            elif action == "mcp_status":
                data = self.a.mcp.sdk_status()
            elif action == "mcp_set_servers":
                if any(j["status"] == "running" for j in self.a.jobs.list(self.a.sid)):
                    raise KisoError("Finish background jobs before replacing MCP servers")
                data = self.a.mcp.set_managed(req["servers"])
            elif action == "mcp_read_resource":
                uri, server = req["uri"], req["serverName"]
                if (
                    not isinstance(uri, str)
                    or not uri.startswith("ui://")
                    or server not in self.a.mcp.clients
                    or "ReadMcpResourceTool" not in self.a.runner.available()
                    or self.a.runner.decide(
                        "ReadMcpResourceTool", {"uri": uri, "server": server}
                    ).action
                    != "allow"
                ):
                    raise KisoError("Expected a permitted ui:// resource from a connected server")
                data = self.a.mcp.clients[server].request("resources/read", {"uri": uri})
            elif action in ("mcp_toggle", "mcp_reconnect"):
                self.a.mcp.toggle(
                    req["serverName"], True if action == "mcp_reconnect" else req["enabled"]
                )
            elif action == "stop_task":
                self.a.jobs.stop(self.a.sid, req["task_id"])
            elif action == "register_repo_root":
                data = {"directory": self.a.add_directory(req.get("directory") or req["path"])}
            elif action == "get_context_usage":
                data = self.a.engine.sdk_context()
            elif action in ("reload_skills", "reload_output_styles"):
                self.a.extensions.refresh_documents()
                if action == "reload_skills":
                    data = {"skills": self._commands()}
                else:
                    data = {"available_output_styles": list(self.a.extensions.styles)}
            elif action == "reload_plugins":
                flags = self.a.reload_plugins(
                    add=req.get("add_plugins", []),
                    hold_on_cache_impact=req.get("hold_on_cache_impact", False),
                )
                ext = self.a.extensions
                data = {
                    "commands": self._commands(),
                    "agents": self._agents(),
                    "plugins": [{"name": k, **v} for k, v in ext.plugins.items()],
                    "error_count": len(ext.warnings) + len(self.a.mcp.failures),
                    **self.a.mcp.sdk_status(),
                    **flags,
                }
            elif action in ("read_file", "seed_read_state"):
                if "Read" not in self.a.runner.available():
                    raise KisoError("Read is disabled")
                if action == "read_file":
                    data = self.a.files.read_file(
                        req["path"],
                        max_bytes=req.get("max_bytes", 1_000_000),
                        encoding=req.get("encoding", "utf-8"),
                    )
                else:
                    self.a.files.seed_read_state(req["path"], req["mtime"])
            elif action == "rewind_files":
                cp = req.get("checkpoint")
                if "user_message_id" in req:
                    cp = self.a.store.checkpoint_for(self.a.sid, req["user_message_id"])
                dry = req.get("dry_run", cp is None)
                if type(dry) is not bool:
                    raise KisoError("Expected a boolean dry_run")
                changed = self.a.rewind(cp, conversation=False, dry_run=dry)
                data = {"files": changed, "filesChanged": changed, "canRewind": True}
            else:
                raise KisoError(f"Unknown control: {action}")
            self._reply(obj, data)
        except (KisoError, ValueError, KeyError, AttributeError, TypeError, OSError) as e:
            self._reply(obj, str(e), True)
            # A failed initialization may have included permissions or hooks.
            # Do not process a queued user message with partial configuration.
            if action == "initialize":
                return False
        return True

    def run(self, *, startup=None):
        if startup is not None:
            self.startup = startup
            self.inbox.put(startup)
        thread = threading.Thread(target=self._reader, daemon=True)
        thread.start()
        rc = 0
        while True:
            item = self.inbox.get()
            if item is None:
                break
            if isinstance(item, Exception):
                raise item
            if item.get("type") == "control_request":
                if not self._control(item):
                    rc = 2
                    break
            elif item.get("type") not in ("keep_alive", "control_cancel_request"):
                prompt, media = user_content(item)
                result = self.a.query(prompt, media=media)
                rc = max(rc, int(result.is_error))
        thread.join(timeout=0.2)
        return rc
