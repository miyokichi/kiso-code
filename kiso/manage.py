"""Administrative CLI commands. None of these require a model request by default."""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import sys
import time
from pathlib import Path

from . import __version__, git
from .agent import Agent
from .commands import export
from .config import Config
from .extensions import Extensions, manifest
from .io import Printer
from .mcp import MCP, configs
from .permissions import Policy
from .storage import Store
from .util import KisoError, dumps, load_json, redact, safe_name, save_json, secure_dir, terminal


def doctor(c, r):
    from .setup import suggestions

    result = {
        "kiso": __version__,
        "python": platform.python_version(),
        "executable": sys.executable,
        "platform": platform.system(),
        "project": str(c.root),
        "trusted": c.trusted,
        "home": str(c.home),
        "settings": c.sources,
        "backend": r.backend,
        "model": r.model,
        "configured_backends": suggestions(c),
        "endpoint": r.base,
        "local_models_only": c.local_models_only,
        "auth": {
            "variable": r.key_env,
            "source": c.auth_source(r),
            "present": bool(r.key or r.aws_credentials),
            "helper": bool(r.key_helper),
            "awsSigV4": bool(r.aws_region),
            "required": r.auth_required(),
        },
        "optional": {
            name: shutil.which(name)
            for name in (
                "git",
                "bash",
                "pwsh",
                "node",
                "pdftotext",
                "bwrap",
                "ollama",
                "tmux",
                "ssh",
            )
        },
        "dependencies": [],
        "warnings": list(c.warnings),
    }
    if r.auth_required():
        result["warnings"].append(f"Set {r.key_env} or select a local backend.")
    if r.backend == "ollama" and not shutil.which("ollama"):
        result["warnings"].append(
            "Ollama CLI not found. Ensure an Ollama HTTP server is running or use --demo."
        )
    if r.prices is None:
        result["warnings"].append("No token prices configured. USD totals are unknown.")
    return result


def insights(store, root):
    sessions = store.sessions(root, -1, include_agents=True)
    out = {
        "sessions": len(sessions),
        "agents": sum(x["kind"] == "agent" for x in sessions),
        "models": {},
        "messages": 0,
        "tools": {},
        "files_edited": 0,
    }
    for s in sessions:
        sid = s["id"]
        for name, u in store.usage(sid).items():
            item = out["models"].setdefault(
                name, {"input_tokens": 0, "output_tokens": 0, "requests": 0}
            )
            for key in item:
                item[key] += u.get(key, 0)
        for row in store.log(sid, full=True):
            if row["kind"] == "retained":
                continue
            out["messages"] += 1
            for call in json.loads(row["data"]).get("calls", []):
                out["tools"][call["name"]] = out["tools"].get(call["name"], 0) + 1
        out["files_edited"] += sum(x["edits"] for x in store.checkpoints(sid))
    return out


def _show(obj, format="text"):
    print(terminal(obj if isinstance(obj, str) else dumps(obj, format == "text")))


def _session_policy(policy, c, db, sid):
    """Interpret diff and restore paths in the same tree used by the conversation."""
    tree = git.saved_worktree(c, db.info(sid)["meta"])
    if tree is not None:
        policy.cwd = policy.root = tree
        policy.roots = [tree]
    return policy


def manage(cmd, ns, c):
    from .cli import launch, make_options, make_policy, make_route

    if cmd == "setup":
        from .setup import setup

        return setup(c, ns)
    if cmd == "bench":
        from .bench import benchmarks

        return benchmarks(c, ns)

    if cmd == "undo-file":
        from .diffs import undo_file

        if ns.no_session_persistence:
            raise KisoError("保存を無効にしているため、過去の編集は復元できません")
        parts = ns.prompt
        if len(parts) not in (2, 3, 4) or (len(parts) > 2 and parts[2] != "apply"):
            raise KisoError("Use kiso undo-file SESSION PATH [apply [REVISION]]")
        db = Store(c.home)
        try:
            sid = db.resolve(c.root, parts[0])
            policy = _session_policy(make_policy(c, ns), c, db, sid)
            report = undo_file(db, sid, policy, parts[1])
            if len(parts) > 2:
                revision = parts[3] if len(parts) == 4 else report["revision"]
                report = undo_file(db, sid, policy, parts[1], dry_run=False, revision=revision)
            elif ns.output_format == "text":
                import shlex

                example = shlex.join(
                    ["kiso", "undo-file", sid, parts[1], "apply", report["revision"]]
                )
                report = (
                    f"取り消す変更\n{report['diff']}\n\n{report['reason']}\n"
                    f"変更はまだ適用されていません。適用するには次を実行します。\n{example}"
                )
            _show(report, ns.output_format)
        finally:
            db.close()
        return 0
    if cmd == "map":
        from .project_map import find, format_map, index

        report = find(index(make_policy(c, ns)), " ".join(ns.prompt))
        _show(format_map(report) if ns.output_format == "text" else report, ns.output_format)
        return 0
    if cmd == "search":
        from .history_search import format_search, search

        if ns.no_session_persistence:
            raise KisoError("保存を無効にしているため、過去の会話は検索できません")
        db = Store(c.home)
        try:
            sid = db.resolve(c.root, ns.resume) if ns.resume is not None else None
            report = search(db, c.root, " ".join(ns.prompt), sid=sid)
            _show(format_search(report) if ns.output_format == "text" else report, ns.output_format)
        finally:
            db.close()
        return 0

    if cmd == "models" and ns.prompt and ns.prompt[0] in ("add", "remove", "default", "use"):
        from .profiles import manage as manage_profiles

        _show(manage_profiles(c, ns), ns.output_format)
        return 0
    if cmd == "pr-comments":
        from .codehost import comments

        _show(comments(c, make_policy(c, ns), " ".join(ns.prompt)), ns.output_format)
        return 0
    route = make_route(
        c,
        ns,
        for_discovery=cmd
        in (
            "doctor",
            "models",
            "sessions",
            "diff",
            "config",
            "trust",
            "untrust",
            "agents",
            "logs",
            "attach",
            "stop",
            "kill",
            "rm",
        ),
    )
    parts = ns.prompt
    raw = " ".join(parts)
    if cmd == "doctor":
        value = doctor(c, route)
    elif cmd == "models":
        from .providers.discovery import inventory

        value = inventory(c, route, raw)
    elif cmd in ("trust", "untrust"):
        if parts:
            raise KisoError("Use --cwd DIRECTORY to select the project")
        path = secure_dir(c.home) / "settings.json"
        settings = load_json(path) if path.exists() else {}
        projects = set(settings.get("trustedProjects", []))
        if cmd == "trust":
            projects.add(str(c.root))
        else:
            projects.discard(str(c.root))
        settings["trustedProjects"] = sorted(projects)
        save_json(path, settings)
        value = {"root": str(c.root), "trusted": cmd == "trust"}
    elif cmd == "config":
        value = {"settings": redact(c.data), "sources": c.sources}
    elif cmd == "diff":
        if ns.latest or ns.resume is not None:
            from .diffs import format_diff, session_diff

            if len(parts) > 1:
                raise KisoError("Use kiso diff --resume SESSION [CHECKPOINT]")
            db = Store(c.home)
            try:
                sid = db.resolve(c.root, ns.resume or None)
                policy = _session_policy(make_policy(c, ns), c, db, sid)
                report = session_diff(db, sid, policy, raw or None)
                value = format_diff(report) if ns.output_format == "text" else report
            finally:
                db.close()
        else:
            value = git.diff(c, raw or None)
    elif cmd == "worktree":
        if parts and parts[0] == "add":
            target, branch = git.create_worktree(c, parts[1] if len(parts) > 1 else None)
            value = {"path": str(target), "branch": branch}
        elif parts and parts[0] == "remove" and len(parts) == 2:
            value = git.remove_worktree(c, c.root / ".kiso/worktrees" / safe_name(parts[1]))
        else:
            value = git.git(c, "worktree", "list")
    elif cmd in ("agents", "logs", "attach", "respawn", "stop", "kill", "rm"):
        from .workers import management

        return management(c, ns, cmd)
    elif cmd in ("sessions", "history", "export", "rewind"):
        db = Store(c.home)
        try:
            if cmd == "sessions":
                from .diagnostics import sessions_for_pr

                rows = (
                    sessions_for_pr(db, c.root, ns.from_pr) if ns.from_pr else db.sessions(c.root)
                )
                for row in rows:
                    meta = json.loads(row.pop("meta", "{}"))
                    row["pr"] = meta.get("pr")
                    row["tags"] = meta.get("tags", {})
                value = (
                    rows
                    if ns.output_format != "text"
                    else "\n".join(
                        f"{r['id']}  {time.strftime('%Y-%m-%d %H:%M', time.localtime(r['updated']))}  {r['name']}"
                        for r in rows
                    )
                )
            else:
                sel = parts[0] if parts else ns.resume
                sid = db.resolve(c.root, sel)
                with Agent(c, store=db, route=route, policy=make_policy(c, ns), resume=sid) as a:
                    if cmd == "history":
                        value = a.transcript(jsonl=ns.output_format != "text")
                    elif cmd == "export":
                        path = Path(parts[1]) if len(parts) > 1 else c.cwd / f"kiso-{sid}.md"
                        value = export(a, path)
                    elif len(parts) < 2:
                        value = db.checkpoints(sid)
                    else:
                        scope = parts[2] if len(parts) > 2 else "both"
                        if scope not in ("chat", "files", "both"):
                            raise KisoError(
                                "Use rewind SESSION CHECKPOINT [chat|files|both] [apply]"
                            )
                        dry_run = parts[-1] != "apply"
                        value = {
                            "dry_run": dry_run,
                            "files": a.rewind(
                                parts[1],
                                conversation=scope != "files",
                                files=scope != "chat",
                                dry_run=dry_run,
                            ),
                        }
        finally:
            db.close()
    elif cmd in ("tools", "skills"):
        opts = make_options(c, ns)
        opts.persist = False
        with Agent(c, route=route, policy=make_policy(c, ns), options=opts) as a:
            a.mcp.discover()
            if cmd == "tools":
                value = (
                    sorted(a.runner.available())
                    if ns.output_format == "text"
                    else [t.public() for t in a.runner.available().values()]
                )
            else:
                value = {
                    k: d.description
                    for k, d in a.extensions.skills.items()
                    if raw.casefold() in (k + " " + d.description).casefold()
                }
    elif cmd in ("init", "review", "ultrareview"):
        ns.prompt = ["/" + cmd, *parts]
        return launch(ns, c, Printer(ns.output_format, verbose=ns.verbose))
    else:
        raise KisoError(f"Unknown command {cmd}")
    _show(value, ns.output_format)
    return 0


def special(cmd, argv):
    if cmd in ("serve", "rc", "remote-control"):
        from .server import serve

        return serve(argv)
    p = argparse.ArgumentParser(prog="kiso " + cmd)
    p.add_argument("--home", type=Path)
    p.add_argument("--cwd", type=Path)
    p.add_argument("--trust-project", action="store_true")
    p.add_argument("--scope", "-s", choices=["project", "user", "local"], default="user")
    p.add_argument("--transport", "-t", choices=["stdio", "http", "sse"], default="stdio")
    p.add_argument("--env", "-e", action="append", default=[])
    p.add_argument("--header", "-H", action="append", default=[])
    p.add_argument("--backend")
    p.add_argument("--tools", default="Read,Glob,Grep")
    p.add_argument("--permission-mode", default="dontAsk")
    p.add_argument("--text", action="store_true")
    p.add_argument("--check", action="store_true")
    if cmd == "auth":
        from .cli import add_env_file_options

        add_env_file_options(p)
        p.add_argument(
            "--all", action="store_true", help="Show credential sources for all backends, offline"
        )
        p.add_argument("--bare", action="store_true")
        p.add_argument("--safe-mode", action="store_true")
        p.add_argument("--restricted", action="store_true")
        p.add_argument("--api-key-env")
        p.add_argument("--base-url")
        p.add_argument("--settings")
        p.add_argument("--setting-sources", default="user,project,local")
        p.add_argument("--local-models-only", action="store_true")
    if cmd == "mcp":
        p.add_argument("--client-id", help="Pre-registered OAuth client ID for mcp add")
        p.add_argument("--callback-port", type=int, help="Fixed loopback port for mcp add")
        p.add_argument("--oauth-scopes", help="Space-separated scopes for mcp add")
        p.add_argument(
            "--auth-server-metadata-url", help="Pin authorization server metadata for mcp add"
        )
        p.add_argument(
            "--client-secret",
            action="store_true",
            help="Prompt for a confidential client's secret on mcp login",
        )
        p.add_argument(
            "--no-browser", action="store_true", help="Print the authorization URL (default)"
        )
        p.add_argument(
            "--paste",
            action="store_true",
            help="Paste the callback URL manually when signing in over SSH",
        )
        p.add_argument(
            "--timeout", type=float, default=300, help="OAuth callback timeout in seconds"
        )
        p.add_argument(
            "--local-only", action="store_true", help="Do not request revocation on logout"
        )
    p.add_argument("action", nargs="?", default="status" if cmd == "auth" else "list")
    p.add_argument("values", nargs="*")
    ns = p.parse_intermixed_args(argv)
    if cmd == "auth":
        c = Config.load(
            ns.cwd,
            home=ns.home,
            trust=ns.trust_project,
            env_file=False if ns.no_env_file else ns.env_file,
            bare=ns.bare,
            safe=ns.safe_mode,
            restricted=ns.restricted,
            settings=ns.settings,
            sources=ns.setting_sources,
            local_models_only=ns.local_models_only,
        )
        return _auth(c, ns)
    c = Config.load(ns.cwd, home=ns.home, trust=ns.trust_project)
    action, values = ns.action, ns.values
    path = (
        c.home / "settings.json"
        if ns.scope == "user"
        else c.root
        / ".kiso"
        / ("settings.json" if ns.scope == "project" else "settings.local.json")
    )
    if cmd == "mcp" and ns.scope == "project":
        path = c.root / ".mcp.json"
    settings = load_json(path) if path.is_file() else {}
    if cmd == "mcp":
        from .mcp import expand_env
        from .mcp_auth import OAuth, has_header

        oauth_changes = {
            k: v
            for k, v in {
                "clientId": ns.client_id,
                "callbackPort": ns.callback_port,
                "scopes": ns.oauth_scopes,
                "authServerMetadataUrl": ns.auth_server_metadata_url,
            }.items()
            if v is not None
        }
        if oauth_changes and action not in ("add", "add-json"):
            raise KisoError("Set OAuth details when adding a server")
        if ns.client_secret and action != "login":
            raise KisoError("Use kiso mcp login NAME --client-secret after adding the client ID")
        if action in ("login", "logout"):
            if len(values) != 1:
                raise KisoError(f"Use kiso mcp {action} NAME")
            name = safe_name(values[0])
            entry = configs(c).get(name)
            if entry is None:
                raise KisoError("Unknown MCP server. Check kiso mcp list")
            # Clearing a login does not require any proxy or custom header values.
            expanded = {
                **entry,
                **expand_env({k: entry[k] for k in ("url", "oauth") if k in entry}),
            }
            client = OAuth(c.home, name, expanded)
            if action == "logout":
                result = client.logout(revoke=not ns.local_only)
                _show(result)
                return int(result["revocation"] == "failed")
            secret = ""
            if ns.client_secret:
                import getpass

                if not sys.stdin.isatty():
                    raise KisoError("Use an interactive terminal to enter a client secret")
                secret = getpass.getpass("OAuth client secret: ")
                if not secret:
                    raise KisoError("Empty client secret")
            _show(client.login(paste=ns.paste, timeout=ns.timeout, secret=secret))
            return 0
        if action == "serve":
            from .mcp_server import run

            return run(c, ns.tools, ns.permission_mode)
        if action in ("list", "get"):
            servers = configs(c)
            if action == "get":
                servers = {values[0]: servers[values[0]]} if values else {}
            if ns.check:
                client = MCP(c, servers)
                try:
                    client.discover()
                    _show(client.status())
                    return int(bool(client.failures))
                finally:
                    client.close()
            _show(
                {
                    k: {
                        "type": v.get("type", "http" if "url" in v else "stdio"),
                        "command": v.get("command"),
                        "disabled": v.get("disabled", False),
                    }
                    for k, v in servers.items()
                }
            )
            return 0
        if not values:
            raise KisoError("Use mcp add NAME -- COMMAND [ARGS], add-json NAME JSON or remove NAME")
        name = safe_name(values[0])
        data = settings.setdefault("mcpServers", {})
        if action == "remove":
            old = data.pop(name, None)
            if old is None:
                raise KisoError("No such server in this scope")
            if isinstance(old, dict) and "url" in old:
                try:
                    binding = expand_env({"url": old["url"], "oauth": old.get("oauth", {})})
                    OAuth(c.home, name, binding).logout(revoke=False)
                except KisoError:
                    print(
                        "Server removed from settings. Its previous OAuth login could not be cleared.",
                        file=sys.stderr,
                    )
        elif action == "add-json" and len(values) == 2:
            data[name] = load_json(values[1])
        elif action == "add" and len(values) >= 2:
            if ns.transport in {"http", "sse"} or values[1].startswith(("https://", "http://")):
                headers = {k.strip(): v.strip() for k, v in (s.split(":", 1) for s in ns.header)}
                data[name] = {
                    "type": "sse" if ns.transport == "sse" else "http",
                    "url": values[1],
                    "headers": headers,
                }
            else:
                env = dict(x.split("=", 1) for x in ns.env)
                data[name] = {"type": "stdio", "command": values[1], "args": values[2:], "env": env}
        else:
            raise KisoError("Invalid MCP action or arguments")
        if oauth_changes:
            if "url" not in data[name] or has_header(data[name]):
                raise KisoError("Configure OAuth on HTTP servers without an Authorization header")
            if ns.callback_port is not None and not 0 <= ns.callback_port <= 65535:
                raise KisoError("Invalid OAuth callback port")
            options = data[name].setdefault("oauth", {})
            if not isinstance(options, dict):
                raise KisoError("MCP oauth must be an object")
            options.update(oauth_changes)
    else:
        from . import marketplace

        if action == "marketplace":
            modified, result = marketplace.manage(settings, c.cwd, values)
            if modified:
                secure_dir(path.parent)
                save_json(path, settings)
            _show(result)
            return 0
        if action == "init" and values:
            _show(marketplace.init((c.cwd / values[0]).resolve()))
            return 0
        plugins = settings.setdefault("plugins", [])
        if not isinstance(plugins, list):
            raise KisoError("Plugin management requires a plugins array")
        if action == "list":
            ext = Extensions(c, Policy(c))
            try:
                _show(ext.plugins)
            finally:
                ext.close()
            return 0
        if not values:
            raise KisoError("Use plugin install PATH, validate PATH or uninstall NAME")
        if action in ("install", "enable", "validate", "details", "update"):
            folder = marketplace.lookup(settings, values[0], c.cwd)
            if not folder.exists():
                folder = next(
                    (
                        Path(p)
                        for p in plugins
                        if Path(p).is_dir() and manifest(Path(p))[0] == values[0]
                    ),
                    folder,
                )
            ext = Extensions(
                Config.load(c.cwd, home=c.home, bare=True), Policy(c), plugin_dirs=[folder]
            )
            try:
                if action in ("validate", "details", "update"):
                    _show(
                        {
                            "plugins": ext.plugins,
                            "warnings": ext.warnings,
                            "skills": list(ext.skills),
                            "hooks": list(ext.hooks),
                            "servers": list(ext.mcp),
                            "loading": "directly from local path",
                        }
                    )
                    return int(bool(ext.warnings))
                if str(folder) not in plugins:
                    plugins.append(str(folder))
            finally:
                ext.close()
        elif action in ("uninstall", "disable", "remove"):
            target = values[0].split("@")[0]
            keep = [
                p
                for p in plugins
                if target not in {p, Path(p).stem, manifest(Path(p))[0] if Path(p).is_dir() else ""}
            ]
            if len(keep) == len(plugins):
                raise KisoError("No such plugin in this scope")
            settings["plugins"] = keep
        else:
            raise KisoError("Invalid plugin action")
    secure_dir(path.parent)
    save_json(path, settings)
    _show(f"Saved {path}")
    return 0


def _auth(c, ns):
    if ns.all:
        if ns.action != "status" or ns.backend or ns.base_url or ns.api_key_env is not None:
            raise KisoError("Use auth status --all without backend overrides")
        from .setup import candidates

        _show({"backends": candidates(c)})
        return 0
    route = c.route(backend=ns.backend, base_url=ns.base_url, key_env=ns.api_key_env)
    key = route.key_env
    if ns.action == "status":
        _show(
            {
                "backend": route.name,
                "apiKeyEnv": key,
                "configured": bool(route.key or route.key_helper or route.aws_credentials),
                "source": c.auth_source(route),
                "required": route.auth_required(),
            }
        )
        return int(route.auth_required())
    from .local import credentials as change_credentials

    _show(change_credentials(c, route, ns.action))
    return 0
