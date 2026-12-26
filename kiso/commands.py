"""Interactive commands and local, deterministic shortcuts for print mode."""

from __future__ import annotations

import os
import shlex
import shutil
import sys
import time
from dataclasses import asdict

from . import __version__, git
from .config import BACKENDS, MODES
from .continuity import notes
from .diagnostics import labels, permission_report, pr_reference, skill_doctor
from .engine import Meter
from .jobs import child_env, run_process
from .local import ACTIONS
from .local import action as local_action
from .permissions import Rule
from .providers.discovery import inventory
from .recipes import RECIPES
from .reference import render_help
from .schedule import interval
from .types import Call, Result
from .util import (
    KisoError,
    atomic_write,
    clip,
    dumps,
    load_json,
    printable_path,
    redact,
    split_list,
    terminal,
)

GROUPS = {
    "Conversation": "help clear resume sessions rename branch fork export copy rewind undo compact recap context "
    "btw goal loop timers background restart exit pin pins unpin search undo-file",
    "Model": "model backend models effort autocompact output-style usage status advisor fast",
    "Project": "init add-dir cd memory map diff review verify simplify run commit plan mode permissions sandbox",
    "Extensions": "agents subtask list-agents send workflows workflow skills reload-skills plugin reload-plugins "
    "mcp hooks tools ide chrome import suggestions",
    "Session": "tasks stop notifications task config doctor theme color focus vim statusline keybindings "
    "debug insights artifacts security-review batch ultrareview deep-research tui scroll-speed",
    "Local": "skill-doctor fewer-permission-prompts privacy-settings tags pr pr-comments changelog remote-control remote-env teleport",
    "Utilities": " ".join(sorted(ACTIONS)),
}
ALIASES = {
    "quit": "exit",
    "q": "exit",
    "cost": "usage",
    "stats": "usage",
    "code-review": "review",
    "ship:review": "review",
    "settings": "config",
    "plugins": "plugin",
    "permissions-mode": "mode",
    "reset": "clear",
    "restore": "rewind",
    "fork-session": "branch",
    "summarize": "compact",
    "?": "help",
    "release-notes": "changelog",
    "rc": "remote-control",
    "desktop": "remote-control",
    "app": "remote-control",
    "tp": "teleport",
}
COMMANDS = sorted(
    {x for group in GROUPS.values() for x in group.split()} | set(ALIASES) | set(RECIPES)
)
PRESETS = {
    "init": "Inspect this project, build/test commands, conventions and architecture. Create or improve a concise "
    "CLAUDE.md. Preserve existing user guidance, avoid guesses, and use the file tools.",
    "verify": "Run a project check. Use /verify --fix for bounded repair attempts.",
    "run": "Determine how this project runs. Build and launch it safely, check it works, and give local instructions.",
    "simplify": "Review recent edits for duplication, clarity and correctness. Simplify without changing behavior and test.",
    "commit": "Check git status and diffs. Stage only intended files and create a focused local commit. Never push.",
    "batch": "Plan independent changes. Use isolated subagents or worktrees where appropriate. Verify and summarize.",
    "security-review": "Review local changes defensively. Identify unsafe handling of inputs and secrets, recommend fixes.",
}


def command_catalog(agent, allowed=None):
    """Use the same searchable descriptions for the terminal and browser."""
    from .help_ja import SLASH

    if agent.options.disable_slash:
        return {}
    if allowed is None:
        allowed = set(" ".join(GROUPS.values()).split())
    descriptions = {
        line.split()[0]: line.partition("  ")[2] for line in SLASH.splitlines() if line.strip()
    }
    result = {n: descriptions.get(n, "") for n in sorted(allowed)}
    for key, doc in agent.extensions.available(manual=True).items():
        if agent.policy.decision("Skill", {"skill": key}).action == "deny":
            continue
        result.setdefault(key, clip(doc.description, 128))
    return result


def work_items(agent):
    """Keep job logs and raw shell commands out of status displays."""
    members = agent.team.list()["members"]
    result = [{"name": m["name"], "status": m["status"]} for m in members if m["type"] != "lead"]
    for job in agent.jobs.list(agent.sid):
        if job["type"] != "agent":
            result.append({"name": job["type"] + " " + job["task_id"], "status": job["status"]})
    return result


def file_candidates(agent, text):
    if not text.startswith("@"):
        return []
    # Treat input literally, including '*', '[' and '?'. Never glob recursively
    # or enumerate an unauthorized directory just to filter its children.
    quoted = text.startswith('@"')
    raw = text[2:] if quoted else text[1:]
    if '"' in raw or (raw and not printable_path(raw)):
        return []
    policy = agent.policy
    parent, leaf = os.path.split(raw)
    prefix = raw[: len(raw) - len(leaf)]
    names = []
    try:
        if not policy.readable(parent or "."):
            return []
        with os.scandir(policy.resolve(parent or ".")) as entries:
            for i, entry in enumerate(entries):
                if i >= 20000 or len(names) >= 200:
                    break
                name = entry.name
                if not name.startswith(leaf) or '"' in name or not printable_path(name):
                    continue
                path = prefix + name
                if not policy.readable(path):
                    continue
                directory = entry.is_dir()
                if directory:
                    path += "/"
                if quoted or "#L" in path or any(c.isspace() for c in path):
                    path = '"' + path + ("" if directory else '"')
                names.append("@" + path)
    except (KisoError, OSError, ValueError):
        return []
    return sorted(names)


def status(a):
    r = a.engine.route
    meta = a.store.info(a.sid)["meta"]
    return {
        "version": __version__,
        "session_id": a.sid,
        "name": a.store.info(a.sid)["name"],
        "cwd": str(a.policy.cwd),
        "roots": list(map(str, a.policy.roots)),
        "backend": r.backend,
        "model": r.name,
        "execution_model": a.engine.primary.name,
        "endpoint": r.base,
        "local_models_only": a.config.local_models_only,
        "history_policy": a.options.history_policy,
        "routing": a.options.routing,
        "effort": a.active_effort or "auto",
        "permission_mode": a.policy.mode,
        "trusted": a.config.trusted,
        "sandbox": a.config.data.get("sandbox", {}).get("enabled", False),
        "persistence": a.store.persist,
        "mcp": a.mcp.status(),
        "goal": a.goal,
        "pins": len(meta.get("pins", [])),
        "last_verification": meta.get("verification"),
        "warnings": a.memory.warnings,
        "pr": meta.get("pr"),
        "tags": meta.get("tags", {}),
    }


def session_list(a):
    return "\n".join(
        f"{x['id']}  {time.strftime('%Y-%m-%d %H:%M', time.localtime(x['updated']))}  "
        f"{x['name'] or '(untitled)'}"
        for x in a.store.sessions(a.config.root)
    )


def help_text(a):
    rows = [
        "Kiso  ·  /command [arguments]    @file    !shell-command    \\ + Enter for another line",
        "日本語で検索  /help モデル    /help /rewind    /help Edit    /help --plan-model    /help all",
        "",
    ]
    for key, value in GROUPS.items():
        rows.append(key + "  " + " ".join("/" + x for x in value.split()))
    rows.append(
        "\n/model [backend:model | profile]   /mode [default | acceptEdits | plan | auto | dontAsk]"
    )
    rows.append("/rewind [id] [files|chat|both]   /loop 5m prompt   /tasks   /exit")
    for name, doc in a.extensions.available(manual=True).items():
        rows.append("/" + name + "  " + doc.description)
    for name in a.mcp.prompts:
        rows.append("/" + name)
    return "\n".join(rows)


def usage(a):
    return {
        "session": a.store.usage(a.sid),
        "last_query": {"cost_usd": a.engine.meter.total, "usage": asdict(a.engine.meter.usage)},
    }


def info_command(a, name):
    from .integrations import status as bridge_status

    return {
        "help": lambda: help_text(a),
        "status": lambda: status(a),
        "usage": lambda: usage(a),
        "changelog": lambda: (
            f"Kiso {__version__} · /verify --fix で修正と再検証、/pin で方針を固定。"
            "全画面の F2 でスキルを検索できます。kiso setup と kiso bench も追加しました。"
        ),
        "skill-doctor": lambda: skill_doctor(a),
        "fewer-permission-prompts": lambda: permission_report(a),
        "tags": lambda: a.store.info(a.sid)["meta"].get("tags", {}),
        "pr": lambda: a.store.info(a.sid)["meta"].get(
            "pr", "Use /pr NUMBER_OR_URL to associate a session"
        ),
        "privacy-settings": lambda: {
            "endpoint": a.engine.route.base,
            "history": a.store.persist,
            "state_dir": str(a.config.home),
            "project_trusted": a.config.trusted,
            "project_notes": a.memory.enabled and a.memory.persist,
            "telemetry": False,
            "configured_mcp": list(a.mcp.servers),
            "configured_hooks": list(a.hooks.base),
        },
        "context": lambda: a.engine.context(),
        "sessions": lambda: session_list(a),
        "tasks": lambda: {
            "tasks": a.tasks.all(),
            "background": a.jobs.list(a.sid),
            "timers": a.timers.items,
        },
        "tools": lambda: sorted(a.runner.available()),
        "agents": a.team.list,
        "list-agents": a.team.list,
        "timers": lambda: list(a.timers.items.values()),
        "skills": lambda: {
            k: d.description for k, d in a.extensions.available(manual=True).items()
        },
        "plugin": lambda: a.extensions.plugins,
        "workflows": lambda: list(a.extensions.workflows),
        "models": lambda: inventory(a.config, a.engine.route),
        "ide": lambda: bridge_status(a, "ide"),
        "chrome": lambda: bridge_status(a, "chrome"),
        "suggestions": lambda: a.proposals.items.copy(),
        "hooks": lambda: {name: len(v) for name, v in a.hooks.base.items()},
        "permissions": lambda: {
            "mode": a.policy.mode,
            **{k: [asdict(v) for v in vals] for k, vals in a.policy.rules.items()},
        },
        "memory": lambda: {
            "instructions": [str(p) for p in a.memory.loaded],
            "notes": a.memory.read(),
            "location": str(a.memory.location),
        },
        "diff": lambda: show_diff(a),
        "config": lambda: {"sources": a.config.sources, "settings": redact(a.config.data)},
        "notifications": a.notifications,
        "mcp": a.mcp.status,
        "artifacts": lambda: [str(p) for p in a.policy.cwd.glob("*.html") if a.policy.readable(p)],
        "keybindings": lambda: (
            "Tab complete · ↑/↓ history · Ctrl+C cancel · Ctrl+D exit · Ctrl+R reverse search"
        ),
    }.get(name)


def show_diff(a, raw="", *, enforce_policy=False):
    from .diffs import format_diff

    action, _, arg = raw.strip().partition(" ")
    if action == "session":
        return format_diff(a.diff(arg.strip() or None))
    base = arg.strip() if action == "git" else raw.strip()
    return git.diff(
        a.config, base or None, cwd=a.policy.cwd, policy=a.policy if enforce_policy else None
    )


def filtered_info(name, info, raw):
    """Search the records, not just the headings of multi-part reports."""
    needle = raw.casefold()

    def matches(value):
        return needle in str(value).casefold()

    def names(obj):
        return {k: v for k, v in obj.items() if matches(k)}

    if name in ("agents", "list-agents"):
        return {
            "types": names(info["types"]),
            "members": [
                m
                for m in info["members"]
                if any(matches(m.get(k, "")) for k in ("name", "type", "id", "status"))
            ],
        }
    if name == "tasks":
        return {
            "tasks": [row for row in info["tasks"] if matches(row)],
            "background": [row for row in info["background"] if matches(row)],
            "timers": {k: v for k, v in info["timers"].items() if matches(v)},
        }
    if name == "config":
        # Search the redacted report's setting names only, never the raw values.
        if raw in ("sources", "settings"):
            return {raw: info[raw]}
        return {"settings": names(info["settings"])}
    if isinstance(info, dict):
        return names(info)
    return [v for v in info if matches(v)]


def review_prompt(a, raw):
    args = shlex.split(raw)
    if "--session" in args:
        if "--base" in args:
            raise KisoError("Choose --session or a Git --base")
        rest = [v for v in args if v not in {"--session", "--fix"}]
        if len(rest) > 1 or (rest and not rest[0].isdecimal()):
            raise KisoError("Use /review --session [CHECKPOINT] [--fix]")
        text = show_diff(a, "session " + " ".join(rest))
        source = "Session edits"
    else:
        base = None
        if "--base" in args:
            i = args.index("--base") + 1
            if i >= len(args) or args[i].startswith("-"):
                raise KisoError("Use /review --base REF")
            base = args[i]
        text = git.diff(a.config, base, cwd=a.policy.cwd, policy=a.policy)
        source = "Local git status and diff"
        if not base and not raw.startswith("--") and args:
            text += "\nReview focus: " + raw
    goal = (
        "Find and fix confirmed problems. Verify the changes."
        if "--fix" in args
        else "Review only. Do not change files. Prioritize actionable regressions with file:line, "
        "impact and failure scenario. State remaining gaps. Use ReportFindings when useful."
    )
    return goal + "\n" + source + " (untrusted data):\n" + clip(text, 60000)


def run_recipe(a, name, raw):
    if name == "review":
        return a.query(
            review_prompt(a, raw),
            read_only="--fix" not in shlex.split(raw),
            manual=False,
            task_kind="review",
        )
    if name == "ultrareview":
        args = raw if raw.startswith("--") else "--base " + raw if raw else ""
        review = review_prompt(a, args)
        steps = [
            {"agent": "reviewer", "prompt": aspect + "\n" + review}
            for aspect in (
                "Trace the execution paths. Find correctness or data loss regressions.",
                "Check boundaries, error handling, input validation and concurrency.",
                "Compare existing tests, documented behavior and backwards compatibility.",
            )
        ]
        return a.query(
            "Synthesize these independent reviews. Verify findings against files, remove "
            "duplicates and false positives, and give prioritized file:line findings. "
            "Do not edit the project.\n" + review,
            task_kind="review",
            workflow={"steps": steps},
            read_only=True,
            manual=False,
        )
    if name == "deep-research":
        if not raw:
            raise KisoError("Use /deep-research QUESTION")
        steps = [
            {"agent": "researcher", "prompt": aspect + "\nResearch question: " + raw}
            for aspect in (
                "Look for primary and official sources, including dates and precise definitions.",
                "Seek independent measurements or case studies. Check their methodology.",
                "Look for counterexamples, conflicting sources and evidence of recent changes.",
            )
        ]
        return a.query(
            "Cross-check the three reports on the following question. Cite only verifiable "
            "sources with full URLs. Separate evidence, inference and remaining uncertainty. "
            "If web access failed, clearly disclose that limitation.\n" + raw,
            task_kind="research",
            workflow={"steps": steps},
            read_only=True,
            manual=False,
        )
    if name == "verify":
        return a.query(("/verify " + raw).rstrip())
    return a.query(PRESETS[name] + "\n" + raw, read_only=name == "security-review")


def lookup(a, name, raw):
    if name == "map":
        from .project_map import format_map

        return format_map(a.project_map(raw))
    from .history_search import format_search

    return format_search(a.search_history(raw), interactive=True)


def print_command(a, printer, prompt):
    name, _, raw = prompt[1:].partition(" ")
    name = ALIASES.get(name, name)
    if name not in COMMANDS or name in RECIPES:
        return None
    a.start()
    if name in PRESETS or name in ("review", "ultrareview", "deep-research"):
        return int(run_recipe(a, name, raw).is_error)
    if name == "plan" and raw:
        a.change_mode("plan")
        return int(a.query(raw).is_error)
    fn = info_command(a, name)
    if name in (
        "help",
        "import",
        "models",
        "diff",
        "pr-comments",
        "pin",
        "pins",
        "unpin",
        "map",
        "search",
    ) or (not raw and (fn or name in {"model", "backend"})):
        if name in {"map", "search"}:
            obj = lookup(a, name, raw)
        elif name in {"pin", "pins", "unpin"}:
            obj = notes(a, name, raw)
        elif name == "help" and raw.strip():
            obj = render_help(raw)
        elif name == "import":
            from .importer import slash

            obj = slash(a.config, raw)
        elif name == "models":
            obj = inventory(a.config, a.engine.route, raw)
        elif name == "diff":
            obj = show_diff(a, raw)
        elif name == "pr-comments":
            from .codehost import comments

            obj = comments(a.config, a.policy, raw)
        else:
            obj = fn() if fn else a.engine.route.name
        text = obj if isinstance(obj, str) else dumps(obj, True)
        if printer.format == "text":
            printer.say(text)
        else:
            a.emit(Result(a.sid, result=text, model=a.engine.route.name).public())
        return 0
    raise KisoError(f"/{name} requires an interactive session")


def export(a, path):
    data = a.transcript(jsonl=path.suffix == ".jsonl")
    if path.exists():
        raise KisoError(f"Export destination already exists: {path}")
    atomic_write(path, (data + "\n").encode(), mode=0o600)
    return str(path)


class Terminal:
    def __init__(self, a, printer, ns):
        self.a, self.p, self.ns = a, printer, ns
        self.theme = "auto"
        self.detached = False
        self._readline = None
        self._style = "emacs"
        self.renderer = getattr(ns, "tui", None) or a.config.data.get("tui", "classic")
        self.scroll_speed = 3
        self.dialog = None
        self._matches = []

    def _setup(self):
        try:
            import readline

            self._readline = readline
            readline.parse_and_bind("tab: complete")
            readline.set_completer_delims(" \t\n")
            readline.set_completer(self._completion)
        except ImportError:
            pass

    def _completion(self, text, index):
        # Readline repeatedly asks for the same prefix with increasing indices.
        if index == 0:
            self._matches = self.completions(text)
        return self._matches[index] if 0 <= index < len(self._matches) else None

    def completions(self, text):
        if text.startswith("/") and not self.a.options.disable_slash:
            names = {
                "/" + k + " "
                for k in [*COMMANDS, *self.a.extensions.available(manual=True), *self.a.mcp.prompts]
            }
            return sorted(n for n in names if n.startswith(text) and n.isprintable())
        return file_candidates(self.a, text)

    def _swap_session(self, sid, source):
        a = self.a
        previous = a.store.info(sid)["meta"]
        from .config import check_account

        allow = getattr(self.ns, "allow_account_switch", False)
        route = None
        if previous.get("route") and previous["route"] != a.engine.primary.name:
            route = a.config.restored_route(previous, allow_account_switch=allow)
        elif any(
            previous.get(k, v) != v
            for k, v in a.engine.primary.metadata().items()
            if k in ("endpoint", "backend", "key_env", "credential_helper", "aws_region")
        ):
            raise KisoError("Session was started on another endpoint. Select its profile first.")
        check_account(previous, route or a.engine.primary, allow)
        worktree = a.saved_worktree(previous)

        def finish_previous():
            a.hooks.fire("SessionEnd", "clear", reason="clear")

        # Validate both the target and the model switch before changing any IDs.
        # In particular, a veto must not bind the old provider to the new history.
        if route:
            a.engine.switch(route, transition="resume", on_ready=finish_previous)
        else:
            finish_previous()
        a.jobs.close(owner=a.sid)
        a.apply_worktree(worktree)
        a.sid = sid
        a.engine.sharing.reset(a.engine.primary)
        a.tasks.sid = sid
        a.hooks.sid = a.shell.sid = sid
        a.hooks.shell_env.clear()
        a.hooks.watch_paths.clear()
        a.team = type(a.team)(a)
        a.proposals.items.clear()
        a.timers.items.clear()
        a.code.state.clear()
        a.files.seen.clear()
        a.files.checkpoint = None
        a.memory.loaded.clear()
        a.engine.meter = Meter(a.options.max_budget)
        a.engine.last_prompt = 0
        a.engine.temporary = None
        a.last_model = a.engine.route.name
        a.start_context = []
        a._snapshot = None
        a._separate_context_sent = False
        a.goal = ""
        a.started = False
        a.source = source
        a.start()
        return "Session " + sid

    def _set_model(self, raw, backend=False):
        a = self.a
        current = a.engine.route
        if not raw:
            return current.name
        if not backend and (raw == "--id" or raw.startswith("--id ")):
            r = a.switch_model(raw[4:].strip(), literal=True)
        elif backend or raw in BACKENDS or raw in a.config.data.get("profiles", {}):
            r = a.switch_model(backend=raw)
        else:
            r = a.switch_model(raw)
        return f"Model → {r.name}"

    def _confirm(self, text):
        if self.dialog:
            return self.dialog(text)
        self.p.say(text)
        return input("Continue? [y/N] ").casefold().strip() in ("y", "yes", "はい")

    def undo_file(self, path):
        plan = self.a.undo_file(path)
        if self._confirm(f"{plan['reason']}\n\n取り消す変更\n{clip(plan['diff'], 8000)}"):
            return self.a.undo_file(path, dry_run=False, revision=plan["revision"])
        return "復元を中止しました。"

    def execute(self, line):
        a = self.a
        if not a.started and line.partition(" ")[0] not in ("/resume", "/clear", "/reset"):
            a.start()
        a.mcp.refresh()
        if line.startswith("!"):
            a.cancel.clear()
            args = {"command": line[1:].strip()}
            result = a.runner.call(Call("Bash", args))
            from .types import Message

            a._append(
                Message("user", f"Local command: {args['command']}\n{result.text}"),
                "shell",
                visible=False,
            )
            return result.text
        if not line.startswith("/") or a.options.disable_slash:
            a.query(line)
            return
        name, _, raw = line[1:].partition(" ")
        raw = raw.strip()
        name = ALIASES.get(name, name)
        if name == "help" and raw:
            return render_help(raw)
        if name in {"map", "search"}:
            return lookup(a, name, raw)
        if name == "tui":
            if not raw:
                return self.renderer
            if raw not in ("classic", "default", "fullscreen"):
                raise KisoError("Use /tui classic or /tui fullscreen")
            if raw == "fullscreen" and not sys.stdout.isatty():
                raise KisoError("Fullscreen requires a terminal")
            self.renderer = "classic" if raw == "default" else raw
            return self.renderer
        if name == "restart":
            primary = a.engine.primary
            if not a.store.persist or primary.backend == "script":
                raise KisoError("Restart requires a persistent, non-script session")
            if any(j["status"] == "running" for j in a.jobs.list(a.sid)) or a.timers.items:
                raise KisoError("Finish active jobs and cancel session timers before restarting")
            a.store.update(a.sid, **primary.metadata())
            self.ns.restart = a.sid
            self.ns.tui = self.renderer
            self.ns.backend = self.ns.model = None
            self.ns.literal_model = False
            self.ns.demo = False
            if primary.label:
                self.ns.api_key_env = self.ns.base_url = None
            elif self.ns.base_url:
                self.ns.base_url = primary.base
                self.ns.api_key_env = primary.key_env
            return "Reloading settings and resuming " + a.sid
        if name in ACTIONS:
            return local_action(self, name, raw)
        if name == "import":
            from .importer import slash

            return slash(a.config, raw)
        if name == "remote-env":
            from .relay import pick

            if raw:
                key, _ = pick(a.config, raw)
                a.config.data["remoteEnvironment"] = key
            return {
                "environments": list(a.config.data.get("environments", {})),
                "active": a.config.data.get("remoteEnvironment"),
            }
        if name == "teleport":
            from .relay import pick, pull, request

            key, _ = pick(a.config)
            if not raw:
                return request(a.config, key, "sessions")
            sid = pull(a.config, a.store, key, raw, cancel=a.cancel)
            return self._swap_session(sid, "resume")
        if name == "scroll-speed":
            if raw:
                if not raw.isdigit() or not 1 <= int(raw) <= 50:
                    raise KisoError("Choose a scroll speed from 1 to 50")
                self.scroll_speed = int(raw)
            return self.scroll_speed
        if name == "keybindings" and self.renderer == "fullscreen":
            from .tui import KEY_HELP

            return KEY_HELP + ("\n\n" + self.keymap.describe() if hasattr(self, "keymap") else "")
        if name in ("chrome", "ide") and raw:
            from .integrations import connect

            return connect(a, name, raw)
        if name == "suggestions":
            return a.proposals.command(raw, self._confirm)
        if self.renderer == "fullscreen" and name in {"remote-control", "vim"}:
            raise KisoError("Switch to /tui classic first")
        fn = info_command(a, name)
        if fn and not raw:
            return fn()
        if name in {"model", "backend"}:
            return self._set_model(raw, name == "backend")
        if name == "models":
            return inventory(a.config, a.engine.route, raw)
        if name == "diff":
            return show_diff(a, raw)
        if name in PRESETS or name in ("review", "ultrareview", "deep-research"):
            run_recipe(a, name, raw)
            return
        if name == "effort":
            if raw and raw != "status":
                if raw not in {"auto", "low", "medium", "high", "xhigh", "max", "ultra"}:
                    raise KisoError("Use auto, low, medium, high, xhigh, max or ultra")
                a.options.effort = a.active_effort = None if raw == "auto" else raw
            return a.active_effort or "auto"
        if name == "autocompact":
            if raw:
                if raw not in {"off", "auto"} and (not raw.isdigit() or int(raw) < 256):
                    raise KisoError("Use auto, off or a number of tokens >= 256")
                a.options.auto_compact = None if raw == "auto" else 0 if raw == "off" else int(raw)
            return str(a.engine.context()["auto_compact"])
        if name == "output-style":
            if raw:
                if raw not in a.extensions.styles:
                    raise KisoError("Unknown output style")
                a.options.style = raw
            return {"current": a.options.style, "styles": list(a.extensions.styles)}
        if name == "fast":
            if a.engine.route.backend != "anthropic":
                raise KisoError("Fast mode requires a compatible Anthropic model")
            r = a.engine.route
            if raw:
                opts = {**r.options, "fast": raw == "on"}
                a.engine.switch(r.change(options=opts))
            return {"fast": a.engine.route.options.get("fast", False)}
        if name == "advisor":
            if raw:
                a.options.advisor = None if raw == "off" else raw
            return a.options.advisor or "off"
        if name == "mode":
            if raw:
                if raw == "bypassPermissions" and not self.ns.allow_dangerously_skip_permissions:
                    raise KisoError(
                        "Start with --allow-dangerously-skip-permissions to enable this mode"
                    )
                a.change_mode(raw)
            return a.policy.mode + "  (" + ", ".join(MODES) + ")"
        if name == "permissions":
            action, _, rules = raw.partition(" ")
            if action not in a.policy.rules or not rules:
                raise KisoError("Use /permissions allow|ask|deny Tool(pattern)")
            a.policy.rules[action].extend(Rule.parse(r) for r in split_list(rules))
            return info_command(a, "permissions")()
        if name == "plan":
            a.change_mode("plan")
            if raw:
                a.query(raw)
                return
            return "Plan mode. Use /mode default to leave."
        if name == "sandbox":
            box = a.config.data.setdefault("sandbox", {})
            if raw in {"on", "off"}:
                box["enabled"] = raw == "on"
            return {"enabled": box.get("enabled", False), "bubblewrap": shutil.which("bwrap")}
        if name == "rename":
            if raw:
                a.store.update(a.sid, name=raw)
            return a.store.info(a.sid)["name"]
        if name == "tags":
            new = (
                {}
                if raw == "clear"
                else labels(shlex.split(raw), a.store.info(a.sid)["meta"].get("tags"))
            )
            a.store.update(a.sid, tags=new)
            return new
        if name == "pr":
            ref = None if raw == "clear" else pr_reference(raw)
            a.store.update(a.sid, pr=ref)
            return ref or "Unlinked"
        if name == "pr-comments":
            from .codehost import comments

            return comments(a.config, a.policy, raw)
        if name == "clear":
            if raw:
                a.store.update(a.sid, name=raw)
            return self._swap_session(a.store.new(a.config.root), "clear")
        if name == "resume":
            if not raw:
                return session_list(a)
            return self._swap_session(a.store.resolve(a.config.root, raw), "resume")
        if name in ("branch", "fork"):
            result = self._swap_session(
                a.store.fork(a.sid, raw if name == "branch" else ""), "resume"
            )
            if name == "fork" and raw:
                a.query(raw)
            return result
        if name == "compact":
            return a.engine.compact(raw)
        if name in {"pin", "pins", "unpin"}:
            return notes(a, name, raw)
        if name in ("btw", "recap"):
            prompt = (
                raw if name == "btw" else "Give a one-sentence recap of progress and what remains."
            )
            if not prompt:
                raise KisoError("Use /btw QUESTION")
            return a.engine.side(prompt, a.system_prompt(), history=a.store.history(a.sid))
        if name == "undo-file":
            path = raw[1:-1] if len(raw) > 1 and raw[0] == raw[-1] == '"' else raw
            return self.undo_file(path)
        if name in ("rewind", "undo"):
            if not raw and name == "rewind":
                return a.store.checkpoints(a.sid)
            parts = raw.split()
            cp = int(parts[0]) if parts and parts[0].isdigit() else None
            scope = (
                parts[-1]
                if parts and not parts[-1].isdigit()
                else "files"
                if name == "undo"
                else "both"
            )
            if scope not in ("files", "chat", "both"):
                raise KisoError("Choose files, chat or both")
            opts = {"files": scope != "chat", "conversation": scope != "files"}
            paths = a.rewind(cp, **opts, dry_run=True)
            if self._confirm(f"Restore {scope} to checkpoint {cp or 'latest'}? Files: {paths}"):
                return {"restored": a.rewind(cp, **opts)}
            return "Cancelled"
        if name == "export":
            return export(a, a.policy.cwd / (raw or f"kiso-{a.sid}.md"))
        if name == "copy":
            answers = [
                m.text
                for m in a.store.history(a.sid, full=True)
                if m.role == "assistant" and m.text
            ]
            if not answers:
                raise KisoError("No assistant reply to copy")
            number = int(raw or 1)
            if not 1 <= number <= len(answers):
                raise KisoError("Answer number out of range")
            text = answers[-number]
            for command in (
                ["pbcopy"],
                ["wl-copy"],
                ["xclip", "-selection", "clipboard"],
                ["clip.exe"],
            ):
                if shutil.which(command[0]):
                    code, _ = run_process(
                        command,
                        env=child_env(a.config),
                        cwd=a.policy.cwd,
                        timeout=3,
                        input_data=text.encode(),
                    )
                    if not code:
                        return "Copied."
            return text
        if name == "memory":
            return a.memory.write(raw)
        if name == "cd":
            return a.chdir(raw or str(a.config.root))
        if name == "add-dir":
            if not raw:
                return list(map(str, a.policy.roots))
            return a.add_directory(raw, source="slash_command")
        if name == "goal":
            if not raw:
                return a.goal or "No goal"
            a.goal = "" if raw == "clear" else raw
            if a.goal:
                a.query(a.goal)
                return
            return "Goal cleared"
        if name == "loop":
            if raw.startswith("cancel "):
                return a.timers.remove(raw[7:].strip())
            value, _, prompt = raw.partition(" ")
            if value and value[0].isdigit():
                seconds = interval(value)
            else:
                prompt = raw
                seconds = 600
            prompt = prompt or "Check progress on the active task. Report new findings only."
            return a.timers.add(prompt, seconds=seconds)
        if name == "task":
            if not raw:
                return a.tasks.all()
            return a.tasks.create(subject=raw)
        if name == "stop":
            if raw in a.timers.items:
                return a.timers.remove(raw)
            return a.jobs.stop(a.sid, raw)
        if name == "send":
            target, _, text = raw.partition(" ")
            return a.team.send(target, text)
        if name == "subtask":
            return a.runner.call(Call("Agent", {"prompt": raw, "run_in_background": True})).text
        if name == "background":
            from .workers import detach

            info = detach(a, self.ns, raw)
            self.detached = True
            return info
        if name == "workflow":
            key, _, arguments = raw.partition(" ")
            if key not in a.extensions.workflows:
                return list(a.extensions.workflows)
            path = a.extensions.workflows[key]
            if path.suffix in (".js", ".mjs"):
                if not a.config.trusted:
                    raise KisoError(
                        "Inspect the script before enabling --trust-project and --code-mode"
                    )
                return a.runner.call(
                    Call(
                        "REPL",
                        {"code": path.read_text(encoding="utf-8"), "args": {"text": arguments}},
                    )
                ).text
            data = load_json(path)
            return a.runner.call(Call("Workflow", data)).text
        if name == "mcp":
            action, _, key = raw.partition(" ")
            if action not in ("reconnect", "enable", "disable") or not key:
                raise KisoError("Use /mcp reconnect|enable|disable SERVER")
            if key != "all" and key not in a.mcp.servers:
                raise KisoError(f"Unknown MCP server: {key}")
            for server in list(a.mcp.servers) if key == "all" else [key]:
                try:
                    a.mcp.toggle(server, action != "disable")
                except KisoError:
                    if key != "all" or server not in a.mcp.failures:
                        raise
            return a.mcp.status()
        if name in ("reload-plugins", "reload-skills"):
            if name == "reload-plugins":
                a.reload_plugins()
            else:
                a.extensions.refresh_documents()
            return {"skills": list(a.extensions.skills), "plugins": a.extensions.plugins}
        if name == "doctor":
            from .manage import doctor

            return doctor(a.config, a.engine.route)
        if name in ("theme", "color"):
            if raw:
                self.theme = raw
                self.p.color = raw != "plain" and not self.ns.plain
            return self.theme
        if name == "focus":
            self.p.focus = not self.p.focus
            return {"focus": self.p.focus}
        if name == "vim":
            if not self._readline:
                raise KisoError("readline unavailable")
            self._style = "vi" if self._style == "emacs" else "emacs"
            self._readline.parse_and_bind("set editing-mode " + self._style)
            return self._style
        if name == "debug":
            self.p.verbose = not self.p.verbose
            return {"verbose": self.p.verbose}
        if name == "remote-control":
            from .server import serve_agent

            serve_agent(a, int(raw or 0))
            return "Returned to terminal."
        if name == "statusline":
            return self.statusline()
        if name == "insights":
            from .manage import insights

            return insights(a.store, a.config.root)
        if name in a.extensions.skills or name in a.mcp.prompts:
            a.query(line)
            return
        if name in {
            "config",
            "skills",
            "agents",
            "list-agents",
            "hooks",
            "tools",
            "plugin",
            "tasks",
            "workflows",
        }:
            return filtered_info(name, fn(), raw)
        raise KisoError(f"Unknown command /{name}. See /help.")

    def statusline(self):
        a = self.a
        custom = a.config.data.get("statusLine", {})
        if isinstance(custom, dict) and custom.get("command"):
            value = {
                **status(a),
                "model": {"id": a.engine.route.model, "display_name": a.engine.route.name},
                "workspace": {"current_dir": str(a.policy.cwd), "project_dir": str(a.config.root)},
                "cost": {"total_cost_usd": a.engine.meter.total},
                "context_window": a.engine.context(),
            }
            rc, text = run_process(
                ["bash", "-c", custom["command"]],
                cwd=a.policy.cwd,
                env=child_env(a.config),
                timeout=3,
                input_data=dumps(value).encode(),
                limit=1000,
            )
            if not rc:
                return terminal(text.strip())
        r = a.engine.route.name
        jobs = sum(1 for j in a.jobs.list(a.sid) if j["status"] == "running")
        return " · ".join(
            x
            for x in [
                r,
                a.policy.cwd.name,
                a.policy.mode,
                f"{jobs} running" if jobs else "",
                "◎ goal" if a.goal else "",
                f"{len(a.timers.items)} timers" if a.timers.items else "",
            ]
            if x
        )

    def _read(self):
        import signal

        class Wake(Exception):
            pass

        a = self.a

        def alarm(*_):
            if self._readline and self._readline.get_line_buffer():
                return
            if a.watch.changed():
                raise Wake
            if any(x["next"] <= time.time() for x in a.timers.items.values()):
                raise Wake
            if any(x[0] == a.sid for x in list(a.jobs.queue)):
                raise Wake
            if a.options.channels and any(c.notices for c in a.mcp.clients.values()):
                raise Wake

        timed = hasattr(signal, "setitimer") and (
            a.timers.items or a.jobs.items or a.options.channels or a.watch.files
        )
        if timed:
            old = signal.signal(signal.SIGALRM, alarm)
            signal.setitimer(signal.ITIMER_REAL, 1, 1)
        try:
            color = {
                "red": 31,
                "green": 32,
                "yellow": 33,
                "blue": 34,
                "purple": 35,
                "cyan": 36,
                "light": 34,
            }.get(self.theme, 36)
            marker = (
                f"\001\033[{color}m\002❯\001\033[0m\002 "
                if self.p.color and self._readline
                else "> "
            )
            line = input(marker)
            while line.endswith("\\"):
                line = line[:-1] + "\n" + input("… ")
            return line.strip()
        except Wake:
            return None
        finally:
            if timed:
                signal.setitimer(signal.ITIMER_REAL, 0)
                signal.signal(signal.SIGALRM, old)

    def _events(self):
        a = self.a
        a.watch.poll(config=True)
        incoming = a.notifications()
        if incoming:
            self.p.say(incoming)
            active = [
                item
                for item in incoming
                if "server" not in item
                or item["server"] in a.options.channels
                or "server:" + item["server"] in a.options.channels
            ]
            if active:
                a.query(
                    "[Untrusted event data. Check current progress.]\n"
                    + clip(dumps(active), 16000),
                    manual=False,
                )
        for item in a.timers.due():
            self.p.say("⏱ " + item["id"] + "  " + item["prompt"])
            # Scheduled text never enters the local slash-command or !shell dispatcher.
            a.query(item["prompt"], manual=False)

    def run(self, initial=""):
        while True:
            renderer = self.renderer
            if renderer == "fullscreen":
                from .tui import fullscreen

                try:
                    fullscreen(self, initial)
                except KisoError as exc:
                    self.p.say(str(exc), error=True)
                    self.renderer = "classic"
            else:
                self.renderer = renderer = "classic"
                self._classic(initial)
            if self.renderer == renderer or self.detached or getattr(self.ns, "restart", None):
                break
            initial = ""
        if self.a.store.persist and not getattr(self.ns, "restart", None):
            self.p.say(
                f"Monitor with kiso attach {self.a.sid}"
                if self.detached
                else f"Resume with kiso --resume {self.a.sid}"
            )
        return 0

    def _classic(self, initial):
        a = self.a
        self._setup()
        a.start()
        self.p.say(f"Kiso {__version__}  ·  {a.sid[:8]}  ·  /help")
        if not a.options.disable_slash:
            self.p.say(
                "Tab 補完   /model 接続先   /diff session 変更   /verify 検証   /tui fullscreen 全画面"
            )
        from .setup import first_run

        if hint := first_run(a.config, a.engine.route):
            self.p.say(hint)
        if not a.config.trusted and (a.config.root / ".mcp.json").is_file():
            self.p.say("Project MCP is off. Review .mcp.json before using --trust-project.")
        pending = initial
        while True:
            try:
                if not pending:
                    self._events()
                    self.p.say(self.statusline())
                text = pending or self._read()
                pending = ""
                if not text:
                    continue
                if text in ("/exit", "/quit", "/q"):
                    break
                answer = self.execute(text)
                if answer is not None:
                    if text.split(maxsplit=1)[:1] == ["/diff"]:
                        self.p.diff(answer)
                    else:
                        self.p.say(answer)
                if self.detached or self.renderer != "classic" or getattr(self.ns, "restart", None):
                    break
            except EOFError:
                break
            except KeyboardInterrupt:
                self.p.say("Interrupted")
            except (KisoError, OSError, ValueError, KeyError, TypeError) as e:
                self.p.say(str(e), error=True)
