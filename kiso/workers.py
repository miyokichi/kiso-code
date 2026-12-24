"""Detached local sessions with private logs and cooperative stop requests."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import git
from .io import Printer
from .storage import Store
from .util import KisoError, dumps, load_json, save_json, secure_dir, terminal, uid

RUNNING = {"starting", "running", "stopping"}


def _state(db, sid, state, **fields):
    with db.write() as conn:
        item = conn.execute("SELECT info FROM workers WHERE sid=?", (sid,)).fetchone()
        info = json.loads(item[0]) if item else {}
        info.update(fields)
        info["updated"] = time.time()
        conn.execute(
            "INSERT OR REPLACE INTO workers VALUES(?,?,?,?)", (sid, os.getpid(), state, dumps(info))
        )


def _launch(c, db, sid, payload):
    if any(x["sid"] == sid and x["state"] in RUNNING for x in _workers(db, c)):
        raise KisoError("This session already has a running worker")
    folder = secure_dir(c.home / "workers" / sid)
    payload = {
        **payload,
        "sid": sid,
        "cwd": payload.get("cwd", str(c.cwd)),
        "home": str(c.home),
        "run": uid(),
    }
    save_json(folder / "request.json", payload)
    _state(db, sid, "starting", run=payload["run"])
    source = Path(__file__).resolve().parent.parent
    # Always import this package, including when invoked from a zipapp.
    code = (
        "import sys; sys.path.insert(0,sys.argv[1]); from kiso.workers import worker; "
        "raise SystemExit(worker(sys.argv[2]))"
    )
    with (
        (folder / "events.jsonl").open("ab") as output,
        (folder / "stderr.log").open("ab") as errors,
    ):
        try:
            proc = subprocess.Popen(
                [sys.executable, "-I", "-c", code, str(source), str(folder / "request.json")],
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=errors,
                start_new_session=True,
                close_fds=True,
            )
        except OSError:
            _state(db, sid, "failed")
            raise
        with db.write() as conn:
            conn.execute(
                "UPDATE workers SET pid=? WHERE sid=? AND state='starting'", (proc.pid, sid)
            )
        # An interactive embedding may stay alive; reap the detached child without blocking.
        threading.Thread(target=proc.wait, daemon=True).start()
    return {
        "session_id": sid,
        "pid": proc.pid,
        "state": "starting",
        "log": str(folder / "events.jsonl"),
    }


def launch_worker(c, ns, argv):
    from .cli import make_options, make_policy, make_route
    from .diagnostics import sessions_for_pr

    make_options(c, ns)
    if ns.input_format != "text" or not (ns.prompt or ns.execute):
        raise KisoError("--bg needs a prompt or --exec COMMAND")
    if ns.execute:
        decision = make_policy(c, ns).decision(
            "Bash", {"command": ns.execute, "run_in_background": True}
        )
        if decision.action == "deny" or decision.locked and decision.action == "ask":
            raise KisoError("Background command denied by policy")
        if ns.prompt:
            raise KisoError("Use either --exec COMMAND or a background model prompt")
    db = Store(c.home)
    try:
        route = None
        if ns.latest or ns.resume is not None or ns.from_pr:
            if ns.session_id:
                raise KisoError("--session-id requires a new session")
            if ns.from_pr:
                rows = sessions_for_pr(db, c.root, ns.from_pr)
                if not rows:
                    raise KisoError("No session linked to this PR")
                sid = rows[0]["id"]
            else:
                sid = db.resolve(c.root, ns.resume)
            meta = db.info(sid)["meta"]
            if git.saved_worktree(c, meta) and ns.worktree is not None:
                raise KisoError("This session already has a worktree")
            if not ns.execute:
                route = make_route(c, ns, meta).metadata()
            if ns.fork_session:
                sid = db.fork(sid, ns.name, kind="background")
            elif ns.name:
                db.update(sid, ns.name)
        else:
            if not ns.execute:
                route = make_route(c, ns).metadata()
            sid = db.new(c.root, ns.name, sid=ns.session_id, kind="background")
        with db.lease(sid):
            value = _launch(c, db, sid, {"argv": list(argv), "origin": os.getcwd(), "route": route})
    finally:
        db.close()
    print(dumps(value))
    return 0


def detach(a, ns, prompt):
    """Transfer the next turn to a separate process with the same route and policy."""
    if not prompt.strip():
        raise KisoError("Use /background PROMPT to detach the next turn")
    if not a.store.persist:
        raise KisoError("Background work needs session persistence")
    if any(x["status"] == "running" for x in a.jobs.list(a.sid)):
        raise KisoError("Finish local jobs before detaching")
    r = a.engine.primary
    args = [
        "--backend",
        r.label or r.backend,
        "--literal-model",
        "--model=" + r.model,
        "--permission-mode",
        a.policy.mode,
        "--max-turns",
        str(a.options.max_turns),
        "--max-tokens",
        str(r.max_tokens),
        "--timeout",
        str(r.timeout),
        "--retries",
        str(r.retries),
        "--setting-sources",
        ns.setting_sources,
        "--max-depth",
        str(a.options.max_depth),
        "--system-prompt-snapshot",
        "on" if a.options.prompt_snapshot else "off",
        "--background-timeout",
        str(a.options.background_timeout),
    ]
    if r.base:
        args += ["--base-url", r.base]
    if not r.key_helper and not r.aws_region:
        args += ["--api-key-env", r.key_env]
    if r.backend == "script":
        args += ["--script", r.options["script"]]
    if ns.chrome is not None:
        args.append("--chrome" if ns.chrome else "--no-chrome")
    if ns.ide:
        args.append("--ide")
    for flag, val in (
        ("--bare", a.config.bare),
        ("--no-env-file", ns.no_env_file),
        ("--safe-mode", a.config.safe),
        ("--restricted", a.config.restricted),
        ("--local-models-only", a.config.local_models_only),
        ("--trust-project", a.config.trusted),
        ("--no-stream", not r.stream),
        ("--verify", a.options.verify),
        ("--auto-route", bool(a.options.routing)),
        ("--no-auto-route", not a.options.routing),
        ("--strict-mcp-config", a.options.strict_mcp),
        ("--disable-slash-commands", a.options.disable_slash),
        ("--no-file-mentions", not a.file_mentions),
        ("--exclude-dynamic-system-prompt-sections", a.options.separate_context),
        ("--forward-subagent-text", a.options.forward_subagents),
        ("--code-mode", ns.code_mode),
        ("--strip-thinking", r.options.get("stripThinking")),
        ("--sandbox", a.config.data.get("sandbox", {}).get("enabled")),
    ):
        if val:
            args.append(flag)
    for flag, val in (
        ("--agent", a.options.agent),
        ("--verify-command", a.options.verify_command),
        ("--fix-attempts", a.options.fix_attempts),
        ("--history-policy", a.options.history_policy),
        ("--tuning", a.options.tuning),
        ("--research-model", a.options.routing.get("research")),
        ("--implementation-model", a.options.routing.get("implementation")),
        ("--review-model", a.options.routing.get("review")),
        ("--plan-model", a.options.plan_model or r.plan_model),
        ("--plan-mode-instructions", a.options.plan_instructions or None),
        ("--agents", ns.agents),
        ("--settings", ns.settings),
        ("--env-file", ns.env_file),
        ("--effort", a.options.effort or "auto"),
        ("--tools", ns.tools),
        ("--tool-format", r.options.get("toolFormat")),
        ("--max-budget-usd", a.options.max_budget),
        ("--prices", ",".join(map(str, r.prices)) if r.prices else None),
        ("--temperature", r.options.get("temperature")),
        ("--context-window", r.window if ns.context_window == r.window else None),
        ("--autocompact", "auto" if a.options.auto_compact is None else a.options.auto_compact),
        ("--advisor", a.options.advisor),
        ("--system-prompt", a.options.system),
        ("--append-system-prompt", a.options.append_system or None),
        ("--append-subagent-system-prompt", a.options.append_child or None),
        ("--json-schema", dumps(a.options.schema) if a.options.schema is not None else None),
        ("--permission-prompt-tool", a.options.permission_tool or None),
        ("--output-style", a.options.style),
    ):
        if val is not None:
            args.append(f"{flag}={val}")
    for flag, values in (
        (
            "--plugin-dir",
            [p for p in a.options.plugin_dirs if p not in a.options.plugin_dirs_no_mcp],
        ),
        ("--plugin-dir-no-mcp", a.options.plugin_dirs_no_mcp),
        ("--mcp-config", a.options.mcp_configs),
        ("--require-tools", a.options.required_tools),
        ("--betas", r.options.get("betas") or ()),
        ("--fallback-model", ns.fallback_model),
        ("--add-dir", a.policy.roots[1:]),
    ):
        for val in values:
            args.append(f"{flag}={val}")
    for flag, action in (
        ("--allowed-tools", "allow"),
        ("--ask-tools", "ask"),
        ("--disallowed-tools", "deny"),
    ):
        for rule in a.policy.rules[action]:
            args += [flag, rule.name + ("(" + rule.pattern + ")" if rule.pattern else "")]
    args += ["--", prompt]
    with a.store.lease(a.sid):
        return _launch(
            a.config,
            a.store,
            a.sid,
            {
                "argv": args,
                "origin": os.getcwd(),
                "active_cwd": str(a.policy.cwd),
                "route": r.metadata(),
            },
        )


def worker(file):
    from .cli import configuration, launch, make_route, parser

    payload = load_json(file)
    sid = payload["sid"]
    folder = Path(file).parent
    db = Store(Path(payload["home"]))
    try:
        os.chdir(payload["origin"])
        ns = parser().parse_intermixed_args(payload["argv"])
        ns.background = ns.latest = ns.fork_session = False
        ns.session_id = ns.resume = ns.from_pr = None
        ns.name = ""
        ns.home = Path(payload["home"])
        ns.cwd = Path(payload["cwd"])
        c = configuration(ns)
    except BaseException:
        _state(db, sid, "failed", exit=2)
        db.close()
        raise
    _state(db, sid, "running")
    stop = threading.Event()
    done = threading.Event()

    def watch():
        while not done.wait(0.25):
            if (folder / ("stop-" + payload["run"])).exists():
                stop.set()
                if not ns.execute:
                    os.kill(os.getpid(), signal.SIGINT)
                break

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    rc = 1
    try:
        info = db.info(sid)
        if str(c.root) != info["root"]:
            raise KisoError("The worker's project root has changed")
        tree = git.saved_worktree(c, info["meta"])
        if tree:
            ns.worktree = None
        if ns.execute:
            from .cli import make_policy
            from .jobs import Jobs, Shell
            from .types import Message

            policy = make_policy(c, ns)
            decision = policy.decision("Bash", {"command": ns.execute, "run_in_background": True})
            if decision.action == "deny" or decision.locked and decision.action == "ask":
                raise KisoError("Background command denied by policy")
            shell = Shell(c, policy, Jobs(), sid)
            with db.lease(sid):
                if ns.worktree is not None:
                    tree, _ = git.create_worktree(c, ns.worktree or None)
                    db.update(sid, worktree=str(tree))
                if tree:
                    policy.cwd = policy.root = tree
                    policy.roots = [tree]
                db.append(sid, Message("user", "!" + ns.execute), "shell")
                output = shell.run("Bash", {"command": ns.execute, "timeout": 3600000}, cancel=stop)
                db.append(sid, Message("assistant", output.text), "shell")
            rc = int(output.error)
            print(
                dumps(
                    {
                        "type": "result",
                        "session_id": sid,
                        "result": output.text,
                        "is_error": output.error,
                    }
                ),
                flush=True,
            )
        else:
            if (
                payload.get("route")
                and make_route(c, ns, info["meta"]).metadata() != payload["route"]
            ):
                raise KisoError(
                    "The worker model or endpoint changed. Select the intended route explicitly "
                    "with --bg --resume."
                )
            rc = launch(
                ns,
                c,
                Printer("stream-json", replay=True, partial=False),
                resume=sid,
                active_cwd=payload.get("active_cwd"),
            )
    except (Exception, KeyboardInterrupt) as e:  # noqa: BLE001 - Report worker termination to the owner.
        print(
            dumps(
                {
                    "type": "result",
                    "is_error": True,
                    "session_id": sid,
                    "result": str(e) or "Interrupted",
                }
            ),
            flush=True,
        )
        rc = 130 if stop.is_set() else 1
    finally:
        done.set()
        _state(
            db,
            sid,
            "stopped" if stop.is_set() or rc == 130 else "failed" if rc else "completed",
            exit=rc,
        )
        db.close()
    return rc


def _workers(db, c):
    rows = db.rows(
        "SELECT w.*,s.name FROM workers w JOIN sessions s ON s.id=w.sid "
        "WHERE s.root=? ORDER BY s.updated DESC",
        str(c.root),
    )
    for r in rows:
        r["info"] = json.loads(r["info"])
        if (
            os.name == "posix"
            and r["state"] in RUNNING
            and time.time() - r["info"]["updated"] > 2
            and (r["pid"] or 0) > 0
        ):
            try:
                os.kill(r["pid"], 0)
            except ProcessLookupError:
                r["state"] = "interrupted"
            except PermissionError:
                pass
    return rows


def management(c, ns, cmd):
    db = Store(c.home)
    try:
        rows = _workers(db, c)
        if cmd == "agents":
            if ns.output_format == "text":
                print(
                    "\n".join(terminal(f"{r['sid']}  {r['state']:<12}  {r['name']}") for r in rows)
                    or "No background sessions. Use kiso --bg 'prompt'."
                )
            else:
                print(dumps(rows))
            return 0
        if not ns.prompt:
            raise KisoError(f"{cmd} needs a session name or ID")
        key = ns.prompt[0]
        found = [r for r in rows if r["name"] == key or r["sid"].startswith(key)]
        if len(found) != 1:
            raise KisoError("Background session is missing or ambiguous")
        row = found[0]
        sid = row["sid"]
        folder = c.home / "workers" / sid
        running = row["state"] in RUNNING
        if cmd in ("stop", "kill"):
            if not running:
                raise KisoError("Session has already stopped")
            (folder / ("stop-" + row["info"]["run"])).touch(mode=0o600)
            print(f"Requested stop for {sid}")
        elif cmd in ("logs", "attach"):
            with (folder / "events.jsonl").open(encoding="utf-8") as stream:
                while True:
                    pos = stream.tell()
                    line = stream.readline()
                    if line.endswith("\n"):
                        if ns.output_format != "text":
                            print(terminal(line.strip()), flush=True)
                        else:
                            obj = json.loads(line)
                            if obj["type"] == "result":
                                print(terminal(obj["result"]), flush=True)
                            elif obj["type"] == "tool_progress" and obj["status"] == "started":
                                print(terminal("→ " + obj["tool_name"]), flush=True)
                        continue
                    if cmd != "attach" or not running:
                        break
                    stream.seek(pos)
                    time.sleep(0.2)
                    running = any(
                        x["sid"] == sid and x["state"] in RUNNING for x in _workers(db, c)
                    )
            if cmd == "attach" and sys.stdin.isatty():
                from .cli import launch

                ns.prompt = []
                ns.resume = sid
                return launch(ns, c, Printer(interactive=True, partial=True), resume=sid)
        elif cmd == "respawn":
            if running:
                raise KisoError("Stop the session before respawning")
            if (
                ns.restricted
                or ns.safe_mode
                or ns.sandbox
                or ns.permission_mode
                or ns.tools is not None
                or ns.deny
                or ns.ask_tools
                or ns.allow
                or ns.backend
                or ns.model
                or ns.base_url
                or ns.api_key_env is not None
                or ns.env_file is not None
                or ns.no_env_file
                or ns.settings is not None
            ):
                raise KisoError(
                    "respawn repeats the saved request. Use --bg --resume to change the model, "
                    "settings or permissions."
                )
            with db.lease(sid):
                payload = load_json(folder / "request.json")
                if c.local_models_only:
                    payload["argv"] = ["--local-models-only", *payload["argv"]]
                print(dumps(_launch(c, db, sid, payload)))
        elif cmd == "rm":
            if running:
                raise KisoError("Stop the session before removing it from the list")
            with db.write() as conn:
                conn.execute("DELETE FROM workers WHERE sid=?", (sid,))
            print("Removed from agents. Transcript and logs retained.")
        return 0
    finally:
        db.close()
