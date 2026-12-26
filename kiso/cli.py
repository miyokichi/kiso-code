"""Command line surface for interactive work and automation."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

from . import __version__
from .agent import Agent
from .config import MODES, Config, check_account
from .engine import Options
from .io import Printer, StreamHost
from .permissions import Policy
from .util import KisoError, dumps, load_json, number, split_list, terminal

COMMANDS = {
    "bench",
    "setup",
    "doctor",
    "auth",
    "sessions",
    "search",
    "map",
    "undo-file",
    "history",
    "agents",
    "logs",
    "attach",
    "stop",
    "kill",
    "respawn",
    "rm",
    "mcp",
    "plugin",
    "plugins",
    "models",
    "tools",
    "config",
    "trust",
    "untrust",
    "export",
    "rewind",
    "version",
    "diff",
    "pr-comments",
    "init",
    "review",
    "ultrareview",
    "purge",
    "auto-mode",
    "worktree",
    "skills",
    "run",
    "serve",
    "remote-control",
    "rc",
    "help",
    "import",
    "relay",
    "remote-diff",
}


def add_env_file_options(p):
    files = p.add_mutually_exclusive_group()
    files.add_argument(
        "--env-file",
        type=Path,
        metavar="PATH",
        help="Read API credentials from PATH instead of the project's .env",
    )
    files.add_argument("--no-env-file", action="store_true", help="Ignore the project's .env file")


def parser():
    p = argparse.ArgumentParser(
        prog="kiso",
        allow_abbrev=False,
        description="Kiso · a Python coding agent with interchangeable model providers",
        epilog="Commands: "
        + ", ".join(sorted(COMMANDS))
        + ". Use /help in a session. 日本語で検索できます。kiso help /model, "
        "kiso help Edit, kiso help --plan-model, kiso help all",
    )
    p.add_argument("-v", "--version", action="version", version=f"kiso {__version__}")
    p.add_argument("prompt", nargs="*", help="Initial prompt or management command")
    p.add_argument(
        "-p", "--print", action="store_true", dest="print_mode", help="Run once and exit"
    )
    p.add_argument("--cwd", type=Path, help="Working directory")
    p.add_argument("--home", type=Path, help="Private settings and history directory (KISO_HOME)")
    backend = p.add_argument_group("model")
    add = backend.add_argument
    add(
        "--backend",
        "--provider",
        help="anthropic, openai, responses, gemini, ollama, bedrock, vertex, foundry, demo or profile",
    )
    add("--model", "-m", help="Model ID, profile or backend:model")
    add(
        "--tuning",
        choices=("auto", "compact", "off"),
        default="auto",
        help="Adapt tool descriptions and instructions to the active model",
    )
    add(
        "--bench-runs",
        type=int,
        default=1,
        help="Iterations of the isolated coding probes (1 to 10)",
    )
    add(
        "--bench-guided",
        action="store_true",
        help="Require Read and, for editing tasks, Edit in the benchmark",
    )
    add(
        "--allow-remote-bench",
        action="store_true",
        help="Permit benchmark requests to external endpoints",
    )
    add(
        "--auto-route",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Select a configured model for each task, using local rules",
    )
    for task in ("research", "implementation", "review"):
        add(f"--{task}-model", metavar="TARGET", help=f"Profile or backend:model for {task}")
    add(
        "--history-policy",
        choices=("ask", "deny", "allow"),
        default="ask",
        help="Require approval before transferring conversation history to another provider",
    )
    add(
        "--literal-model",
        action="store_true",
        help="Treat --model as an exact ID on --backend or the resumed endpoint",
    )
    add("--base-url", help="Override the API base URL")
    add(
        "--local-models-only",
        action="store_true",
        help="Require numeric loopback addresses for built-in model API connections",
    )
    add("--api-key-env", help="Credential name in the environment or .env")
    add_env_file_options(backend)
    add("--fallback-model", action="append", default=[], metavar="BACKEND:MODEL")
    add("--plan-model", metavar="BACKEND:MODEL", help="Temporarily use this model in plan mode")
    add(
        "--plan-mode-instructions",
        help="Additional planning instructions, applied only in plan mode",
    )
    add("--no-stream", action="store_true", help="Request a complete JSON response")
    add(
        "--verify",
        action="store_true",
        help="Check the project after the answer, repairing failed tests",
    )
    add(
        "--verify-command",
        metavar="COMMAND",
        help="Verify with this exact shell command under normal permissions",
    )
    add("--fix-attempts", type=int, default=2, help="Maximum verification repair attempts (0 to 5)")
    add(
        "--tool-format",
        choices=["native", "hermes", "json", "qwen", "schema"],
        help="Opt in to a text tool-call format",
    )
    add(
        "--strip-thinking",
        action="store_true",
        help="Remove a leading <think> block, buffering the response",
    )
    add("--effort", choices=["low", "medium", "high", "xhigh", "max", "ultra", "auto"])
    add("--max-tokens", type=int)
    add(
        "--context-window",
        type=int,
        help="Model context size in tokens for compaction, and num_ctx for Ollama",
    )
    add("--temperature", type=float, help="Sampling temperature when supported")
    add("--max-turns", type=int)
    add("--max-budget-usd", type=float)
    add("--prices", help="Input,output[,cache read,cache write] USD per million tokens")
    add("--timeout", type=float, help="Model HTTP timeout in seconds")
    add("--retries", type=int)
    add("--autocompact", metavar="auto|off|TOKENS")
    add("--script", metavar="FILE", help="Replay deterministic JSONL responses without network")
    add("--demo", action="store_true", help="Use the offline file-list demo")
    add("--betas", action="append", default=[])
    add("--advisor", metavar="MODEL")
    session = p.add_argument_group("sessions")
    add = session.add_argument
    select = session.add_mutually_exclusive_group()
    select.add_argument("-c", "--continue", action="store_true", dest="latest")
    select.add_argument("-r", "--resume", nargs="?", const="", metavar="ID_OR_NAME")
    select.add_argument(
        "--from-pr",
        metavar="NUMBER_OR_URL",
        help="Resume the latest project session linked to a PR",
    )
    add("--fork-session", action="store_true")
    add(
        "--allow-account-switch",
        action="store_true",
        help="Accept a changed profile accountId when resuming",
    )
    add(
        "--link-pr",
        metavar="NUMBER_OR_URL",
        help="Associate this local session with a pull request",
    )
    add(
        "--metadata",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Non-secret local session labels",
    )
    add("--session-id")
    add("--name", "-n", default="")
    add("--no-session-persistence", action="store_true")
    add("--worktree", "-w", nargs="?", const="", metavar="NAME")
    add("--tmux", action="store_true", help="Start an interactive worktree in tmux")
    add(
        "--teammate-mode",
        choices=["in-process", "auto", "tmux"],
        help="Display local agent activity",
    )
    add("--background", "--bg", action="store_true")
    add("--exec", dest="execute", metavar="COMMAND")
    add("--background-timeout", type=float, default=120)
    add(
        "--remote-control",
        "--rc",
        nargs="?",
        const="",
        metavar="NAME",
        help="Start a private loopback control panel",
    )
    ui = p.add_mutually_exclusive_group()
    ui.add_argument(
        "--desktop",
        action="store_true",
        help="Open the PySide6 app if installed, otherwise the browser",
    )
    ui.add_argument("--web", action="store_true", help="Open the local app in your default browser")
    add("--remote-control-session-name-prefix", metavar="PREFIX")
    add(
        "--cloud",
        "--remote",
        action="store_true",
        help="Use the configured self-hosted stdio runner",
    )
    add("--environment", metavar="NAME", help="Select a self-hosted Kiso runner")
    add("--ref", metavar="GIT_REF", help="Create a fresh worktree on a consenting remote runner")
    add("--correlation-id", help="Request identifier for a remote runner")
    add(
        "--teleport",
        nargs="?",
        const="",
        metavar="ID",
        help="List relay sessions or import a transcript locally",
    )
    add("--port", type=int, help="Loopback panel port, default 8765, 0 selects an available port")
    add("--agent")
    add("--agents", metavar="JSON_OR_FILE")
    add("--max-depth", type=int, default=2)
    add("--output-style")
    add("--system-prompt")
    add("--system-prompt-file", type=Path)
    add("--system-prompt-snapshot", choices=["on", "off"], default="on")
    add("--exclude-dynamic-system-prompt-sections", action="store_true")
    for flag in ("append-system-prompt", "append-subagent-system-prompt"):
        add("--" + flag)
        add("--" + flag + "-file", type=Path)
    cfg = p.add_argument_group("settings and permissions")
    add = cfg.add_argument
    add("--settings", metavar="JSON_OR_FILE")
    add("--setting-sources", default="user,project,local")
    add(
        "--trust-project",
        action="store_true",
        help="Enable this project's executable settings for this run",
    )
    add("--bare", action="store_true")
    add("--safe-mode", action="store_true")
    add("--restricted", action="store_true")
    add(
        "--sandbox",
        action="store_true",
        help="Run Bash inside Linux bubblewrap, fail closed if unavailable",
    )
    add("--code-mode", action="store_true", help="Offer a JavaScript REPL using Node.js 22.13+")
    add("--add-dir", action="append", default=[])
    add("--permission-mode", choices=MODES)
    add("--dangerously-skip-permissions", action="store_true")
    add("--allow-dangerously-skip-permissions", action="store_true")
    add("--allowedTools", "--allowed-tools", action="append", default=[], dest="allow")
    add("--disallowedTools", "--disallowed-tools", action="append", default=[], dest="deny")
    add("--ask-tools", action="append", default=[])
    add(
        "--require-tools",
        action="append",
        default=[],
        metavar="NAMES",
        help="Require a successful call to each named tool in the main turn. Does not grant permission.",
    )
    add(
        "--tools", metavar="NAMES", help="Comma-separated names, default, or empty to disable tools"
    )
    add("--permission-prompt-tool")
    add("--permission-prompts", choices=["host", "deny", "stdio"], default="host")
    add("--mcp-config", action="append", default=[])
    add("--strict-mcp-config", action="store_true")
    add("--channels", action="append", default=[])
    add(
        "--dangerously-load-development-channels",
        dest="dev_channels",
        action="append",
        default=[],
        help="Listen for messages on explicitly configured local development servers",
    )
    add(
        "--chrome",
        action=argparse.BooleanOptionalAction,
        help="Use the configured Chrome MCP bridge",
    )
    add("--ide", action="store_true", help="Connect to a configured IDE MCP bridge or a single LSP")
    add("--plugin-dir", action="append", default=[])
    add(
        "--plugin-dir-no-mcp",
        action="append",
        default=[],
        help="Load a local plugin without its MCP servers",
    )
    add(
        "--plugin-url",
        action="append",
        default=[],
        help="Trust a temporary HTTPS ZIP plugin, optionally #sha256=...",
    )
    add("--disable-slash-commands", action="store_true")
    add(
        "--no-file-mentions",
        action="store_true",
        help="Keep @file references as text, without attaching file contents",
    )
    add("--init", action="store_true")
    add("--init-only", action="store_true")
    add("--maintenance", action="store_true")
    io = p.add_argument_group("input and output")
    add = io.add_argument
    add("--input-format", choices=["text", "stream-json"], default="text")
    add(
        "--await-initialize",
        action="store_true",
        help="Require an initial SDK setup request on trusted stdin",
    )
    add(
        "--initialize-fields",
        choices=["settings"],
        help="Load SDK settings before creating the session",
    )
    add("--output-format", choices=["text", "json", "stream-json"], default="text")
    add("--json-schema", help="JSON schema string or file")
    add("--include-partial-messages", action="store_true")
    add("--replay-user-messages", action="store_true")
    add("--forward-subagent-text", action="store_true")
    add("--include-hook-events", action="store_true")
    add(
        "--prompt-suggestions",
        action="store_true",
        help="Ask the active model for an optional follow-up suggestion",
    )
    add("--verbose", action="store_true")
    add("--debug", action="store_true")
    add("--debug-file", type=Path)
    add("--ax-screen-reader", "--no-color", action="store_true", dest="plain")
    add("--tui", choices=["classic", "fullscreen"], help="Interactive renderer (default: classic)")
    return p


def _read_startup(ns, source):
    """Read the trusted SDK launch envelope before loading settings or tools."""
    from .extensions import local_plugins

    if ns.input_format != "stream-json" or ns.output_format != "stream-json" or ns.prompt:
        raise KisoError(
            "--await-initialize requires stream-json input and output, without a prompt"
        )
    if ns.init_only or ns.background:
        raise KisoError("Cannot initialize a background or init-only session from stdin")
    if ns.initialize_fields and ns.settings is not None:
        raise KisoError("Choose one settings source, --initialize-fields or --settings")
    line = source.readline(16_000_001)
    if not line or len(line) > 16_000_000:
        raise KisoError("Expected an SDK initialize request of at most 16 million characters")
    obj = json.loads(line)
    if (
        not isinstance(obj, dict)
        or obj.get("type") != "control_request"
        or not isinstance(obj.get("request_id"), str)
        or not isinstance(obj.get("request"), dict)
        or obj["request"].get("subtype") != "initialize"
    ):
        raise KisoError("The first SDK request must be initialize")
    req = obj["request"]
    if ns.initialize_fields:
        if not isinstance(req.get("settings"), dict):
            raise KisoError("Expected a settings object in initialize")
        ns.settings = req["settings"]
    elif "settings" in req:
        raise KisoError("Use --initialize-fields=settings to accept SDK settings")
    if "mcpServers" in req:
        if not isinstance(req["mcpServers"], dict):
            raise KisoError("Expected an MCP server object")
        if req["mcpServers"] and (ns.safe_mode or ns.restricted):
            raise KisoError("MCP is disabled in this mode")
        ns.mcp_config.append({"mcpServers": req["mcpServers"]})
    for path, skip in local_plugins(req.get("plugins", [])):
        (ns.plugin_dir_no_mcp if skip else ns.plugin_dir).append(path)
    return obj


def configuration(ns):
    c = Config.load(
        ns.cwd,
        home=ns.home,
        trust=ns.trust_project,
        settings=ns.settings,
        bare=ns.bare,
        safe=ns.safe_mode,
        restricted=ns.restricted,
        local_models_only=ns.local_models_only,
        env_file=False if ns.no_env_file else ns.env_file,
        sources=ns.setting_sources,
    )
    if ns.sandbox:
        c.data.setdefault("sandbox", {})["enabled"] = True
    if ns.code_mode:
        c.data["codeMode"] = True
    if (ns.ide or ns.chrome or ns.dev_channels) and (c.restricted or c.safe):
        raise KisoError(
            "IDE, browser and channel integrations are disabled in safe and restricted modes"
        )
    c.integrations = {"chrome": ns.chrome, "ide": True if ns.ide else None}
    return c


def make_route(c, ns, previous=None, *, for_discovery=False):
    prices = [float(s) for s in ns.prices.split(",")] if ns.prices else None
    if ns.demo and ns.script:
        raise KisoError("--demo and --script are mutually exclusive")
    backend = "demo" if ns.demo else "script" if ns.script else ns.backend
    model = ns.model
    literal = ns.literal_model
    if literal and not model:
        raise KisoError("Use --literal-model with --model ID")
    # A bare model name is relative to the saved provider. Changing an endpoint
    # explicitly is the only way to accept a changed custom URL on resume.
    restored = None
    if previous and previous.get("route") and not backend and (literal or not c.qualified(model)):
        backend, _, saved = previous["route"].partition(":")
        if ns.base_url is None and ns.api_key_env is None:
            restored = c.restored_route(previous, allow_account_switch=ns.allow_account_switch)
        elif (
            ns.base_url is None
            and previous.get("endpoint") != c.route(backend=backend, model=saved, literal=True).base
        ):
            raise KisoError("Re-select --base-url before sending this conversation.")
        if not model:
            model = saved
            literal = True
    route = c.route(
        model,
        backend,
        base_url=ns.base_url,
        key_env=ns.api_key_env,
        for_discovery=for_discovery,
        stream=False if ns.no_stream else None,
        timeout=ns.timeout,
        retries=ns.retries,
        max_tokens=ns.max_tokens,
        prices=prices,
        literal=literal,
    )
    check_account(previous, route, ns.allow_account_switch)
    opts = dict(restored.options if restored else route.options)
    if ns.context_window is not None:
        window = number(ns.context_window, "context window", integer=True, minimum=1024)
        route = route.change(window=window)
        if route.backend == "ollama":
            opts["options"] = {**opts.get("options", {}), "num_ctx": window}
    if ns.temperature is not None:
        opts["temperature"] = number(ns.temperature, "temperature", maximum=2)
    if ns.tool_format:
        opts["toolFormat"] = ns.tool_format
    if ns.strip_thinking:
        opts["stripThinking"] = True
    if ns.betas:
        opts["betas"] = split_list(ns.betas)
    if ns.script:
        opts["script"] = str(Path(ns.script).expanduser().resolve())
    return route.change(options=opts)


def make_policy(c, ns):
    return Policy(
        c,
        mode="bypassPermissions" if ns.dangerously_skip_permissions else ns.permission_mode,
        allow=ns.allow,
        ask=ns.ask_tools,
        deny=ns.deny,
        additional=ns.add_dir,
        tools=ns.tools,
    )


def make_options(c, ns, interactive=False):
    remote = [v for group in ns.plugin_url for v in group.split()]
    if any(not v.startswith("https://") for v in remote):
        raise KisoError("--plugin-url requires an HTTPS ZIP URL")
    if (remote or ns.plugin_dir or ns.plugin_dir_no_mcp) and (c.safe or c.restricted):
        raise KisoError("Plugins are disabled in safe and restricted modes")
    if ns.prompt_suggestions and not (
        ns.print_mode and ns.output_format == "stream-json" and ns.verbose
    ):
        raise KisoError("Prompt suggestions require -p --output-format stream-json --verbose")
    if ns.system_prompt is not None and ns.system_prompt_file:
        raise KisoError("Use --system-prompt or --system-prompt-file")

    def combine(path, txt):
        return "\n\n".join(x for x in [path.read_text(encoding="utf-8") if path else "", txt] if x)

    compact = ns.autocompact or c.data.get("autoCompactWindow", "auto")
    threshold = (
        None
        if compact == "auto"
        else 0
        if compact in ("off", 0, "0")
        else number(compact, "autocompact", minimum=256, integer=True)
    )
    turns = ns.max_turns if ns.max_turns is not None else c.data.get("maxTurns", 50)
    cap = (
        number(ns.max_budget_usd, "max budget", minimum=1e-9)
        if ns.max_budget_usd is not None
        else None
    )
    stdio_approval = ns.permission_prompt_tool == "stdio" or ns.permission_prompts == "stdio"
    if stdio_approval and (ns.input_format != "stream-json" or ns.output_format != "stream-json"):
        raise KisoError(
            "stdio permissions require --input-format stream-json --output-format stream-json"
        )
    if ns.no_session_persistence and ns.background:
        raise KisoError("--bg requires session persistence for the worker request and logs")
    if ns.no_session_persistence and (ns.latest or ns.resume is not None or ns.from_pr):
        raise KisoError("Cannot resume a session when persistence is off")
    if ns.fork_session and not ns.latest and ns.resume is None and not ns.from_pr:
        raise KisoError("--fork-session requires --continue or --resume")
    effort = ns.effort or c.data.get("effortLevel")
    from .routing import settings as routing_settings

    return Options(
        routing=routing_settings(c, ns),
        tuning=ns.tuning,
        history_policy=ns.history_policy,
        required_tools=split_list(ns.require_tools),
        verify=ns.verify,
        verify_command=ns.verify_command,
        fix_attempts=number(ns.fix_attempts, "fix attempts", integer=True, maximum=5),
        repeat_error_limit=number(
            c.data.get("repeatErrorLimit", 3), "repeatErrorLimit", integer=True
        ),
        max_turns=number(turns, "max turns", minimum=1, integer=True),
        max_budget=cap,
        max_depth=number(ns.max_depth, "max depth", integer=True, maximum=8),
        auto_compact=threshold,
        system=ns.system_prompt_file.read_text(encoding="utf-8")
        if ns.system_prompt_file
        else ns.system_prompt,
        prompt_snapshot=ns.system_prompt_snapshot == "on" and not ns.bare,
        separate_context=ns.exclude_dynamic_system_prompt_sections,
        append_system=combine(ns.append_system_prompt_file, ns.append_system_prompt),
        append_child=combine(
            ns.append_subagent_system_prompt_file, ns.append_subagent_system_prompt
        ),
        style=ns.output_style or c.data.get("outputStyle", "default"),
        effort=None if effort == "auto" else effort,
        advisor=ns.advisor,
        plan_model=ns.plan_model,
        plan_instructions=ns.plan_mode_instructions or "",
        prompt_suggestions=ns.prompt_suggestions,
        fallbacks=split_list(ns.fallback_model or c.data.get("fallbackModel", []))
        if not (ns.demo or ns.script)
        else [],
        schema=load_json(ns.json_schema, label="schema") if ns.json_schema else None,
        persist=not ns.no_session_persistence,
        interactive=interactive,
        partial=interactive or ns.include_partial_messages,
        plugin_dirs=[*ns.plugin_dir, *ns.plugin_dir_no_mcp, *remote],
        plugin_dirs_no_mcp=ns.plugin_dir_no_mcp,
        agents=load_json(ns.agents, label="agents") if ns.agents else {},
        agent=ns.agent or c.data.get("agent"),
        allow_agent_model=not any(
            (ns.backend, ns.model, ns.demo, ns.script, ns.base_url, ns.api_key_env is not None)
        ),
        disable_slash=ns.disable_slash_commands,
        disable_file_mentions=ns.no_file_mentions,
        mcp_configs=ns.mcp_config,
        strict_mcp=ns.strict_mcp_config,
        forward_subagents=ns.forward_subagent_text,
        channels=split_list([ns.channels, ns.dev_channels]),
        teammate_mode=ns.teammate_mode or c.data.get("teammateMode", "in-process"),
        background_timeout=number(ns.background_timeout, "background timeout", maximum=86400),
        setup="maintenance" if ns.maintenance else "init" if ns.init or ns.init_only else "",
        permission_tool=""
        if ns.permission_prompt_tool == "stdio"
        else ns.permission_prompt_tool or "",
    )


@contextlib.contextmanager
def open_agent(c, ns, options, *, resume=None, **kwargs):
    from .diagnostics import labels, pr_reference, sessions_for_pr
    from .storage import Store

    select = resume if resume is not None else "" if ns.latest else ns.resume
    if (select is not None or ns.from_pr) and ns.session_id:
        raise KisoError("Use --session-id for new sessions and --resume for existing sessions")
    ref = pr_reference(ns.link_pr) if ns.link_pr else None
    with contextlib.closing(Store(c.home, options.persist)) as store:
        previous = None
        if ns.from_pr:
            matches = sessions_for_pr(store, c.root, ns.from_pr)
            if not matches:
                raise KisoError(
                    "No local conversation linked to this PR. Set --link-pr to associate a session."
                )
            select = matches[0]["id"]
        if select is not None:
            select = store.resolve(c.root, select)
            previous = store.info(select)["meta"]
        route = make_route(c, ns, previous)
        extras = {}
        if ns.metadata:
            extras["tags"] = labels(ns.metadata, (previous or {}).get("tags"))
        if ref:
            extras["pr"] = ref
        with Agent(
            c,
            options=options,
            route=route,
            policy=make_policy(c, ns),
            store=store,
            resume=select,
            session_id=ns.session_id,
            name=ns.name,
            fork=ns.fork_session,
            **kwargs,
        ) as a:
            if extras:
                store.update(a.sid, **extras)
            yield a


def launch(ns, c, printer, *, resume=None, active_cwd=None):
    interactive = printer.interactive
    options = make_options(c, ns, interactive)
    prompt = " ".join(ns.prompt)
    if ns.input_format == "stream-json" and (ns.output_format != "stream-json" or prompt):
        raise KisoError("Use --output-format stream-json and provide input on stdin")
    if (
        ns.input_format == "text"
        and not interactive
        and not sys.stdin.isatty()
        and not ns.init_only
    ):
        piped = sys.stdin.read()
        prompt = "\n\n".join(x for x in (prompt, piped) if x)
    if not interactive and not (
        prompt.strip() or ns.init_only or ns.input_format == "stream-json" or options.agent
    ):
        raise KisoError("Provide a prompt or pipe input to kiso -p")
    with open_agent(
        c,
        ns,
        options,
        resume=resume,
        emit=printer,
        approve=printer.approve if interactive and ns.permission_prompts == "host" else None,
        ask=printer.ask if interactive else None,
    ) as a:
        if not prompt and a.agent_doc:
            prompt = a.agent_doc.meta.get("initialPrompt", "")
        if ns.worktree is not None:
            info = a.enter_worktree(ns.worktree or None)
            if interactive or ns.verbose:
                printer.say(info, error=True)
        if active_cwd and str(a.policy.cwd) != active_cwd:
            a.chdir(active_cwd)
        if ns.init_only:
            a.start()
            return 0
        if ns.input_format == "stream-json":
            host = StreamHost(a, printer)
            if ns.permission_prompt_tool == "stdio" or ns.permission_prompts == "stdio":
                a.approve = host.request
                a.ask = host.ask
            return host.run(startup=getattr(ns, "_startup", None))
        if interactive:
            from .commands import Terminal

            return Terminal(a, printer, ns).run(prompt)
        if prompt.startswith("/") and not options.disable_slash:
            from .commands import print_command

            ret = print_command(a, printer, prompt)
            if ret is not None:
                return ret
        result = a.query(prompt)
        return 130 if result.subtype == "interrupted" else int(result.is_error)


def _run(argv):
    # A normal interactive launch opens the local app. Explicit commands, pipes
    # and scripts keep their existing input/output contracts.
    if not argv and sys.stdin and sys.stdin.isatty() and sys.stdout and sys.stdout.isatty():
        argv = ["--desktop"]
    p = parser()
    command = None
    # Permit location/global options on either side of a management command.
    i = 0
    while i < len(argv):
        if argv[i] in (
            "--home",
            "--cwd",
            "--env-file",
            "--settings",
            "--setting-sources",
            "--environment",
            "--output-format",
        ):
            i += 2
        elif argv[i] in (
            "--trust-project",
            "--bare",
            "--no-env-file",
            "--no-session-persistence",
            "--no-file-mentions",
            "--safe-mode",
            "--restricted",
            "--local-models-only",
        ) or argv[i].startswith(
            (
                "--home=",
                "--cwd=",
                "--env-file=",
                "--settings=",
                "--environment=",
                "--setting-sources=",
                "--output-format=",
            )
        ):
            i += 1
        else:
            break
    if i and i < len(argv) and argv[i] in COMMANDS:
        prefix = argv[:i]
        if argv[i] == "help":
            # Only the output format is relevant to offline help. Keep switch-like
            # search terms after "help", never search paths or settings contents.
            prefix = ["--output-format=" + p.parse_args(prefix).output_format]
        argv = [argv[i], *prefix, *argv[i + 1 :]]
    if argv and argv[0] in COMMANDS:
        command = argv[0]
        argv = argv[1:]
        if command == "help":
            from .reference import cli_help

            return cli_help(argv, p)
        if command == "version":
            print(__version__)
            return 0
        if command == "import":
            from .importer import main as import_settings

            return import_settings(argv)
        if command == "purge":
            from .purge import main as purge

            return purge(argv)
        if command == "auto-mode":
            from .auto_mode import main as auto_mode

            return auto_mode(argv)
        if command in {"mcp", "plugin", "plugins", "serve", "remote-control", "rc", "auth"}:
            from .manage import special

            return special(command, argv)
    end = argv.index("--") if "--" in argv else len(argv)
    ns = p.parse_intermixed_args(
        ["--tmux" if x == "--tmux=classic" and i < end else x for i, x in enumerate(argv)]
    )
    if ns.web:
        ns.desktop = True
    if ns.initialize_fields and not ns.await_initialize:
        raise KisoError("--initialize-fields requires --await-initialize")
    if ns.await_initialize:
        if (
            command not in (None, "run")
            or ns.desktop
            or ns.tmux
            or ns.environment
            or ns.cloud
            or ns.teleport is not None
            or ns.remote_control is not None
        ):
            raise KisoError("SDK initialization requires a local stream-json session")
        ns._startup = _read_startup(ns, sys.stdin)
    if ns.desktop:
        if command not in (None, "run") or ns.cloud or ns.environment or ns.teleport is not None:
            raise KisoError("--desktop launches the local control panel")
        ns.remote_control = ns.remote_control or ""
    if ns.tmux:
        if (
            command not in (None, "run")
            or ns.cloud
            or ns.environment
            or ns.remote_control is not None
        ):
            raise KisoError("--tmux is for interactive local worktrees")
        from .multiplex import launch as tmux_launch

        return tmux_launch(configuration(ns), ns, argv)
    if command == "relay":
        from .relay import run

        return run(configuration(ns), ns)
    if ns.cloud or ns.environment or ns.teleport is not None or command == "remote-diff":
        if command not in (None, "run", "remote-diff"):
            raise KisoError("Use --teleport for remote session selection")
        from .relay import client

        result = client(configuration(ns), ns, command)
        if result is not None:
            return result
    elif ns.ref or ns.correlation_id:
        raise KisoError("--ref and --correlation-id require --environment")
    if ns.remote_control is not None and command in (None, "run"):
        from .server import serve_options

        return serve_options(ns)
    c = configuration(ns)
    if command and command != "run":
        from .manage import manage

        return manage(command, ns, c)
    if ns.background:
        from .workers import launch_worker

        return launch_worker(c, ns, argv)
    if ns.execute:
        raise KisoError("--exec requires --bg")
    chat = (
        not ns.print_mode
        and ns.input_format == "text"
        and ns.output_format == "text"
        and sys.stdin.isatty()
    )
    if ns.tui == "fullscreen" and not (chat and sys.stdout.isatty()):
        raise KisoError("--tui fullscreen requires an interactive terminal")
    with contextlib.ExitStack() as stack:
        debug = None
        if ns.debug_file or ns.debug:
            path = ns.debug_file or c.home / "debug.jsonl"
            path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            debug = stack.enter_context(path.open("a", encoding="utf-8"))
        printer = Printer(
            ns.output_format,
            interactive=chat,
            verbose=ns.verbose,
            partial=ns.include_partial_messages or chat,
            replay=ns.replay_user_messages,
            hook_events=ns.include_hook_events,
            debug=debug,
        )
        printer.color &= not ns.plain and "NO_COLOR" not in os.environ
        while True:
            ns.restart = None
            outcome = launch(ns, c, printer)
            if not ns.restart:
                return outcome
            ns.resume = ns.restart
            ns.prompt = []
            ns.latest = ns.fork_session = ns.init = ns.maintenance = False
            ns.name = ""
            ns.from_pr = ns.link_pr = ns.session_id = ns.worktree = None
            ns.metadata = []
            c = configuration(ns)


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        return _run(args)
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        return 1
    except (KisoError, OSError, ValueError, sqlite3.Error, KeyError, TypeError, re.error) as e:
        if any(
            arg in ("json", "stream-json", "--output-format=json", "--output-format=stream-json")
            for arg in args
        ) and any(x.startswith("--output-format") for x in args):
            print(
                dumps(
                    {
                        "type": "result",
                        "subtype": "error_initialization",
                        "is_error": True,
                        "result": str(e),
                        "session_id": "",
                        "num_turns": 0,
                    }
                )
            )
        else:
            print("kiso: " + terminal(e), file=sys.stderr)
        return 2
