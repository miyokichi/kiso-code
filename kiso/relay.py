"""One request over a user-defined stdio transport, typically SSH.

Trust is provided by the SSH connection or the process boundary. A relay is
never a network listener. Commands, paths, credentials, models, and permission
rules live on the worker. They are not supplied by the wire request.
"""

from __future__ import annotations

import base64
import contextlib
import json
import sys
import tempfile
import uuid

from . import git
from .jobs import child_env, run_process
from .storage import Store
from .types import Message
from .util import KisoError, clip, dumps, number, safe_name, terminal, uid

VERSION = "kiso-relay/1"
MAX_INPUT = 1_000_000
MAX_OUTPUT = 16_000_000


def pick(config, key=None):
    envs = config.data.get("environments", {})
    if not key:
        key = config.data.get("remoteEnvironment") or (next(iter(envs)) if len(envs) == 1 else None)
    if not key or key not in envs:
        raise KisoError(
            "Select a configured self-hosted runner with --environment NAME. "
            "Available: " + (", ".join(envs) or "none")
        )
    return key, envs[key]


def request(config, key, operation, *, stream=None, cancel=None, correlation=None, **data):
    if config.safe or config.restricted:
        raise KisoError("Remote execution disabled in safe and restricted modes")
    if config.local_models_only and operation == "query":
        raise KisoError("Local models only. Remote model execution is disabled on this client.")
    key, spec = pick(config, key)
    argv = spec.get("command") if isinstance(spec, dict) else None
    if not isinstance(argv, list) or not argv or not all(isinstance(x, str) and x for x in argv):
        raise KisoError("Each environment needs a command argument array")
    correlation = safe_name(correlation or uid(), "correlation ID")
    body = {
        "protocol": VERSION,
        "op": operation,
        "correlation": correlation,
        "stream": stream is not None,
        **data,
    }
    raw = dumps(body).encode() + b"\n"
    if len(raw) > MAX_INPUT:
        raise KisoError("Remote request exceeds 1 MB")
    env = child_env(config)
    for var in ("KISO_HOME", "KISO_BACKEND", "KISO_MODEL"):
        env.pop(var, None)
    env["CLAUDE_RUNNER_CORRELATION_ID"] = correlation
    env["KISO_RUNNER_ENVIRONMENT"] = key
    timeout = number(spec.get("timeout", 1200), "runner timeout", minimum=0.1, maximum=86400)
    fragments = []
    pending_size = 0
    reply = None

    def read(chunk):
        nonlocal pending_size, reply
        parts = chunk.split("\n")
        for i, part in enumerate(parts):
            pending_size += len(part.encode())
            if pending_size > MAX_OUTPUT:
                raise KisoError("Remote frame exceeds 16 MB")
            if part:
                fragments.append(part)
            if i == len(parts) - 1:
                return
            line = "".join(fragments)
            fragments.clear()
            pending_size = 0
            try:
                item = json.loads(line)
            except (ValueError, RecursionError) as exc:
                raise KisoError("Expected a Kiso relay frame on stdout") from exc
            if (
                not isinstance(item, dict)
                or item.get("protocol") != VERSION
                or item.get("correlation") != correlation
                or reply is not None
            ):
                raise KisoError("Mismatched relay response")
            if "event" in item:
                if not isinstance(item["event"], dict) or "data" in item or "error" in item:
                    raise KisoError("Invalid relay event")
                if stream:
                    stream(item["event"])
            else:
                reply = item

    with tempfile.TemporaryFile() as err:
        rc, _ = run_process(
            argv,
            cwd=config.cwd,
            env=env,
            timeout=timeout,
            input_data=raw,
            cancel=cancel,
            on_data=read,
            stderr=err,
            limit=0,
        )
        if reply and reply.get("error"):
            raise KisoError("Remote runner: " + clip(str(reply["error"]), 2000))
        if rc or pending_size or not reply or "data" not in reply:
            err.seek(0)
            detail = terminal(err.read(1200).decode(errors="replace"))
            raise KisoError(f"Relay {key} did not return a complete answer (exit {rc}). {detail}")
    return reply["data"]


def receive(config, ns, body, send):
    """Called only by the explicitly invoked 'kiso relay' process."""
    from .cli import make_options, make_policy, open_agent

    op = body["op"]
    sid = body.get("session")
    if sid is not None:
        sid = safe_name(sid, "remote session selector")
    if op in ("sessions", "transcript", "diff"):
        with contextlib.closing(Store(config.home)) as store:
            sessions = []
            for row in store.sessions(config.root, 500):
                metadata = json.loads(row["meta"])
                if metadata.get("runner_protocol") == VERSION:
                    sessions.append(
                        {"session_id": row["id"], "name": row["name"], "updated": row["updated"]}
                    )
            if op == "sessions":
                return sessions
            if not sid:
                raise KisoError("A remote session ID is required")
            sid = store.resolve(config.root, sid)
            metadata = store.info(sid)["meta"]
            if metadata.get("runner_protocol") != VERSION:
                raise KisoError("Only relay sessions can be exported")
            with store.lease(sid):
                if op == "diff":
                    policy = make_policy(config, ns)
                    cwd = git.saved_worktree(config, metadata) or config.root
                    if cwd != config.root:
                        policy.cwd = policy.root = cwd
                        policy.roots = [cwd]
                    return {
                        "session_id": sid,
                        "diff": git.diff(
                            config, metadata.get("base_commit"), cwd=cwd, policy=policy
                        ),
                    }
                messages = []
                for m in store.history(sid):
                    # Only the active, portable context, not provider-private replay data.
                    value = m.encode()
                    value["native"] = {}
                    messages.append(value)
                return {"session_id": sid, "messages": messages}
    if op != "query":
        raise KisoError("Unknown relay operation")
    prompt = body.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise KisoError("Expected a nonempty prompt")
    if ns.tools is None:
        ns.tools = "Read,Glob,Grep"
    ns.permission_mode = ns.permission_mode or "dontAsk"
    if (
        ns.no_session_persistence
        or ns.latest
        or ns.resume is not None
        or ns.prompt
        or ns.session_id
    ):
        raise KisoError("Set the session and prompt on the client, not the runner command")
    if sid:
        with contextlib.closing(Store(config.home)) as db:
            sid = db.resolve(config.root, sid)
            if db.info(sid)["meta"].get("runner_protocol") != VERSION:
                raise KisoError("Only relay sessions can be resumed")
    if body.get("ref") and sid:
        raise KisoError("--ref only applies to new sessions")
    if body.get("ref") and ns.worktree is None:
        raise KisoError(
            "This runner does not permit --ref. Configure --worktree on the relay first."
        )
    opts = make_options(config, ns, False)
    opts.partial = bool(body.get("partial"))
    if body.get("max_turns") is not None:
        opts.max_turns = min(
            opts.max_turns, number(body["max_turns"], "max turns", integer=True, minimum=1)
        )
    if body.get("budget") is not None:
        cap = number(body["budget"], "request budget", minimum=1e-9)
        opts.max_budget = min(cap, opts.max_budget or cap)

    def output(event):
        if body.get("stream") and event.get("type") != "result":
            send(event=event)

    commit = None
    if not sid and (body.get("ref") or ns.worktree is not None):
        ref = body.get("ref") or "HEAD"
        if (
            not isinstance(ref, str)
            or ref.startswith("-")
            or not all(ch.isalnum() or ch in ".-_/" for ch in ref)
            or ".." in ref
            or len(ref) > 250
        ):
            raise KisoError("Use a plain branch, tag or commit for --ref")
        commit = git.git(
            config, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}"
        ).strip()
    with open_agent(config, ns, opts, resume=sid, emit=output) as a:
        meta = {"runner_protocol": VERSION, "correlation": body["correlation"]}
        if commit:
            a.enter_worktree("relay-" + a.sid[:10], ref=commit)
            meta["base_commit"] = commit
        a.store.update(a.sid, **meta)
        answer = a.query(prompt, manual=False).public()
        answer["correlation_id"] = body["correlation"]
        answer["worktree"] = str(a.worktree) if a.worktree else None
        return answer


def run(config, ns):
    correlation = ""

    def send(**frame):
        buf = dumps({"protocol": VERSION, "correlation": correlation, **frame})
        if len(buf.encode()) > MAX_OUTPUT:
            raise KisoError("Remote response exceeds 16 MB")
        print(buf, flush=True)

    try:
        raw = sys.stdin.buffer.readline(MAX_INPUT + 1)
        if len(raw) > MAX_INPUT or not raw.endswith(b"\n"):
            raise KisoError("Invalid relay request size or framing")
        body = json.loads(raw)
        if not isinstance(body, dict) or body.get("protocol") != VERSION:
            raise KisoError("Unsupported relay protocol")
        correlation = safe_name(body["correlation"], "correlation ID")
        config.environment["CLAUDE_RUNNER_CORRELATION_ID"] = correlation
        send(data=receive(config, ns, body, send))
        return 0
    except (KisoError, ValueError, TypeError, KeyError, OSError, RecursionError) as exc:
        send(error=clip(str(exc), 1600))
        return 1


def _portable_message(value):
    """Normalize a transport message before it can enter the local database."""
    if (
        not isinstance(value, dict)
        or not isinstance(value.get("calls", []), list)
        or not isinstance(value.get("media", []), list)
    ):
        raise KisoError("Malformed remote message")
    try:
        m = Message.decode({**value, "native": {}})
        if (
            m.role not in ("user", "assistant", "tool")
            or not all(isinstance(s, str) for s in (m.id, m.text, m.call_id, m.name))
            or not m.id
            or not isinstance(m.error, bool)
            or (m.calls and m.role != "assistant")
            or (m.role == "tool" and not m.call_id)
            or any(
                not isinstance(c.arguments, dict)
                or not all(isinstance(s, str) for s in (c.id, c.name, c.error))
                or not c.id
                or not c.name
                for c in m.calls
            )
        ):
            raise KisoError("Malformed remote message")
        for item in m.media:
            if not isinstance(item.data, str) or not isinstance(item.mime, str):
                raise KisoError("Malformed remote attachment")
            base64.b64decode(item.data, validate=True)
        return m
    except (TypeError, ValueError, RecursionError) as exc:
        raise KisoError("Malformed remote message") from exc


def pull(config, db, key, selector, *, cancel=None):
    if not db.persist:
        raise KisoError("Importing a session requires persistence")
    selector = safe_name(selector, "remote session selector")
    key, _ = pick(config, key)
    data = request(config, key, "transcript", session=selector, cancel=cancel)
    records = data.get("messages") if isinstance(data, dict) else None
    if not isinstance(records, list) or len(records) > 20000:
        raise KisoError("Invalid remote session")
    remote_id = data.get("session_id")
    try:
        if not isinstance(remote_id, str) or str(uuid.UUID(remote_id)) != remote_id:
            raise KisoError("Invalid remote session ID")
        try:
            target = str(uuid.UUID(selector))
        except ValueError:
            target = None
        if target and target != remote_id:
            raise KisoError("Mismatched remote session ID")
        history = [_portable_message(value) for value in records]
        return db.import_history(
            config.root,
            "import " + key + " " + selector[:10],
            history,
            source=key,
            remote_id=remote_id,
        )
    except (ValueError, TypeError, RecursionError) as exc:
        raise KisoError("Invalid remote session") from exc


def client(config, ns, command):
    key, _ = pick(config, ns.environment)
    if ns.background or ns.execute or ns.input_format != "text" or ns.remote_control is not None:
        raise KisoError("A relay needs a foreground text request")

    def show(value):
        if ns.output_format == "text" and isinstance(value, str):
            print(terminal(value))
        else:
            print(dumps(value, ns.output_format == "text"))

    if ns.teleport is not None:
        if not ns.teleport:
            show(request(config, key, "sessions"))
            return 0
        if ns.latest or ns.resume is not None or ns.no_session_persistence or ns.session_id:
            raise KisoError("--teleport creates a new local session")
        with contextlib.closing(Store(config.home)) as db:
            sid = pull(config, db, key, ns.teleport)
        if not ns.prompt and (ns.print_mode or not sys.stdin.isatty()):
            show({"session_id": sid, "source": key, "remote_id": ns.teleport})
            return 0
        # Continue locally only when the user explicitly supplied a new prompt
        # or is in the interactive terminal.
        ns.resume = sid
        return None
    if command == "remote-diff":
        if len(ns.prompt) != 1:
            raise KisoError("Use remote-diff SESSION_ID --environment NAME")
        data = request(config, key, "diff", session=ns.prompt[0])
        show(data["diff"] if ns.output_format == "text" else data)
        return 0
    if (
        ns.latest
        or ns.from_pr
        or ns.model
        or ns.plan_model
        or ns.tuning != "auto"
        or ns.auto_route is not None
        or ns.research_model
        or ns.implementation_model
        or ns.review_model
        or ns.verify
        or ns.verify_command
        or ns.fix_attempts != 2
        or ns.history_policy != "ask"
        or ns.plan_mode_instructions
        or ns.backend
        or ns.base_url
        or ns.api_key_env is not None
        or ns.env_file is not None
        or ns.no_env_file
        or ns.tools is not None
        or ns.permission_mode
        or ns.demo
        or ns.script
        or ns.allow
        or ns.ask_tools
        or ns.deny
        or ns.require_tools
        or ns.add_dir
        or ns.system_prompt is not None
        or ns.system_prompt_file
        or ns.append_system_prompt
        or ns.append_system_prompt_file
        or ns.append_subagent_system_prompt
        or ns.append_subagent_system_prompt_file
        or ns.context_window is not None
        or ns.max_tokens is not None
        or ns.fallback_model
        or ns.advisor
        or ns.effort
        or ns.temperature is not None
        or ns.tool_format
        or ns.prices
        or ns.worktree is not None
        or ns.no_session_persistence
        or ns.json_schema
        or ns.agent
        or ns.mcp_config
        or ns.plugin_dir
        or ns.plugin_dir_no_mcp
        or ns.plugin_url
        or ns.sandbox
        or ns.dangerously_skip_permissions
    ):
        raise KisoError(
            "Configure the model, tools, sandbox and permissions on the runner. "
            "Use --resume ID or --ref BRANCH on the client."
        )
    prompt = " ".join(ns.prompt)
    if not sys.stdin.isatty():
        prompt = "\n\n".join(x for x in (prompt, sys.stdin.read(MAX_INPUT + 1)) if x)
    if not prompt.strip():
        show(request(config, key, "sessions"))
        return 0
    stream = ns.output_format == "stream-json"
    result = request(
        config,
        key,
        "query",
        prompt=prompt,
        session=ns.resume,
        ref=ns.ref,
        correlation=ns.correlation_id,
        max_turns=ns.max_turns,
        budget=ns.max_budget_usd,
        partial=ns.include_partial_messages,
        stream=(lambda event: print(dumps(event), flush=True)) if stream else None,
    )
    if ns.output_format == "text":
        show(result["result"])
        print(terminal(f"Runner {key} · {result['session_id']}"), file=sys.stderr)
    else:
        show(result)
    return int(result["is_error"])
