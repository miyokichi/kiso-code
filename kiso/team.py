"""Subagents: isolated histories, shared checklist and budget, local messaging."""

from __future__ import annotations

import threading
from concurrent import futures
from dataclasses import replace

from . import git
from .types import Output
from .util import Denied, KisoError, clip, dumps, uid


class Team:
    def __init__(self, agent):
        self.a = agent
        if agent.parent:
            self.lock = agent.parent.team.lock
            self.members = agent.parent.team.members
        else:
            self.lock = threading.RLock()
            self.members = {
                "lead": {"id": agent.sid, "type": "lead", "name": "lead", "status": "active"}
            }
            for row in agent.store.children(agent.sid):
                if saved := row["meta"].get("agent_info"):
                    if saved["name"] in self.members:
                        continue
                    if saved["status"] == "active":
                        saved["status"] = "interrupted"
                    self.members[saved["name"]] = saved

    def list(self):
        with self.lock:
            return {
                "types": {k: d.description for k, d in self.a.extensions.agents.items()},
                "members": [m.copy() for m in self.members.values()],
            }

    def _lookup(self, key):
        with self.lock:
            for name, m in self.members.items():
                if key in (name, m["id"]):
                    return m
        raise KisoError(f"Unknown local agent {key}")

    def send(self, target, text):
        sender = self.a.sid
        from .types import Call

        wake = []
        with self.lock:
            recipients = (
                [m for m in self.members.values() if m["id"] != sender]
                if target == "*"
                else [self._lookup(target)]
            )
            for m in recipients:
                if m["status"] == "stopped":
                    raise Denied(f"Agent {m['name']} was cancelled")
                if m["id"] == sender:
                    raise Denied("Choose a different recipient")
            queued = []
            for m in recipients:
                if m["status"] == "active":
                    if not self.a.store.rows("SELECT 1 FROM sessions WHERE id=?", m["id"]):
                        raise KisoError("Agent still starting, retry delivery")
                    self.a.store.send(m["id"], sender, text)
                    queued.append(m["name"])
                else:
                    wake.append(m)
        resumed = []
        for m in wake:
            result = self.a.runner.call(
                Call(
                    "Agent",
                    {
                        "prompt": text,
                        "resume": m["id"],
                        "subagent_type": m["type"],
                        "run_in_background": True,
                    },
                )
            )
            if result.error:
                raise KisoError(result.text)
            resumed.append(result.details)
        return {"queued": queued, "resumed": resumed}

    def run(self, args, cid, *, hook=False, workflow_job=None):
        from .agent import Agent

        a = self.a
        if a.depth >= a.options.max_depth:
            raise Denied("Subagent depth limit reached")
        if not hook and not a.policy.visible("Agent"):
            raise Denied("Agent unavailable")
        kind = args.get("subagent_type", "general-purpose")
        old = None
        if args.get("resume"):
            old = self._lookup(args["resume"])
            if old["status"] == "active":
                raise KisoError("Agent is already running. Use SendMessage.")
            kind = old["type"]
        if kind not in a.extensions.agents:
            raise KisoError(f"Unknown subagent {kind}")
        doc = a.extensions.agents[kind]
        meta = doc.meta
        trusted = doc.trusted
        background = not hook and args.get("run_in_background", meta.get("background", False))
        detached = background or workflow_job is not None
        label = old["name"] if old else args.get("name") or kind + "-" + uid()[:6]
        info = {
            "id": old["id"] if old else uid(),
            "type": kind,
            "name": label,
            "status": "active",
            "team": args.get("team_name", (old or {}).get("team", "default")),
        }
        route = a.engine.temporary or a.engine.route
        model = (
            args.get("model")
            or (old or {}).get("model")
            or (meta.get("model") if trusted else None)
        )
        info.update(
            model=model,
            effort=args.get("effort") or (old or {}).get("effort") or meta.get("effort"),
        )
        if model and model != "inherit":
            candidate = a.config.related_route(route, model)
            if (
                candidate.base != route.base
                or candidate.backend != route.backend
                or candidate.key_env != route.key_env
                or candidate.key_helper is not route.key_helper
                or candidate.aws_region != route.aws_region
                or candidate.label != route.label
            ):
                raise Denied(
                    "A subagent cannot switch credential profiles. Select it at the session level."
                )
            route = candidate
        mode = meta.get("permissionMode")
        policy = a.policy.child(mode=mode)
        inherited_denials = list(a.runner.extra_deny)
        meter = a.engine.meter
        provider = a.engine.provider if route is a.engine.route else None
        cfg = a.config
        isolate = not old and (
            args.get("isolation") == "worktree" or trusted and meta.get("isolation") == "worktree"
        )
        if not trusted and isolate:
            raise Denied("An untrusted project agent may not change roots")
        if isolate and (a.policy.mode == "plan" or not a.policy.visible("EnterWorktree")):
            raise Denied("Worktree isolation unavailable under parent policy")
        if isolate:
            decision = a.runner.decide("EnterWorktree", {})
            if (
                decision.action == "deny"
                or decision.action == "ask"
                and not (
                    not detached
                    and a.confirm("EnterWorktree", {"agent": label}, {"reason": decision.reason})
                )
            ):
                raise Denied("Worktree creation not approved")
        with self.lock:
            if label in self.members and not old:
                raise KisoError(f"Agent name already taken: {label}")
            if old and (self.members.get(label) is not old or old["status"] == "active"):
                raise KisoError("Agent is already running")
            self.members[label] = info
        pane = None

        def emit(event):
            if pane:
                pane.notify(event)
            if event["type"] not in {"result", "stream_event"} and (
                a.options.forward_subagents
                or event["type"] not in {"assistant", "user"}
                or any(b["type"].startswith("tool_") for b in event["message"]["content"])
            ):
                a._emit({**event, "agent_id": info["id"], "parent_tool_use_id": cid})

        def execute(job=None):
            nonlocal cfg, pane
            child = None
            try:
                if not hook:
                    start = a.hooks.fire(
                        "SubagentStart", kind, agent_id=info["id"], agent_type=kind
                    )
                    if start.blocked:
                        raise Denied(start.reason)
                    context = "\n".join(start.context)
                else:
                    context = ""
                if isolate:
                    target, branch = git.create_worktree(cfg)
                    info.update(worktree=str(target), branch=branch)
                    policy.roots = [target]
                    policy.cwd = policy.root = target
                    cfg = replace(cfg, cwd=target, root=target)
                elif old and old.get("worktree"):
                    from pathlib import Path

                    target = Path(old["worktree"])
                    if (
                        not target.is_dir()
                        or target.resolve() != target
                        or not (target / ".git").is_file()
                    ):
                        raise KisoError("Agent worktree no longer exists")
                    policy.roots = [target]
                    policy.cwd = policy.root = target
                    cfg = replace(cfg, cwd=target, root=target)
                    info.update(worktree=str(target), branch=old.get("branch"))
                opts = replace(
                    a.options,
                    agent=kind,
                    schema=args.get("schema"),
                    setup="",
                    interactive=False,
                    permission_tool="",
                    max_turns=min(25, a.options.max_turns),
                    append_system=a.options.append_child + "\n" + context,
                    agents={**a.options.agents, kind: {**meta, "prompt": doc.body}}
                    if trusted
                    else a.options.agents,
                    effort=info["effort"] or a.active_effort,
                    plugin_dirs=list(a.extensions.resolved_dirs),
                    plugin_dirs_no_mcp=list(a.extensions.resolved_skip_mcp),
                )
                if hook:
                    cfg = replace(cfg, data={**cfg.data, "disableAllHooks": True})
                child = Agent(
                    cfg,
                    route=route,
                    provider=provider,
                    policy=policy,
                    options=opts,
                    store=a.store,
                    emit=emit,
                    session_id=None if old else info["id"],
                    resume=info["id"] if old else None,
                    name=label,
                    approve=None if detached or hook else a.approve,
                    ask=None if detached or hook else a.ask,
                    parent=a,
                    parent_call=cid,
                    cancel=job.cancel if job else a.cancel,
                )
                if not hook:
                    a.store.update(child.sid, agent_info=info)
                    if (
                        a.options.teammate_mode in ("tmux", "auto")
                        and not a.parent
                        and a.options.interactive
                    ):
                        from .multiplex import MonitorPane

                        pane = MonitorPane(a, label)
                child.runner.custom.update(a.runner.custom)
                child.engine.meter = meter
                child.runner.extra_deny.extend(inherited_denials)
                if not hook:
                    child.hooks.callbacks = {k: list(v) for k, v in a.hooks.callbacks.items()}
                    child.hooks.remote = a.hooks.remote
                if hook:
                    child.hooks.base = {}
                    child.hooks.local = {}
                result = child.query(args["prompt"])
                info["status"] = "failed" if result.is_error else "idle"
                if job and job.cancel.is_set():
                    info["status"] = "stopped"
                if not hook:
                    a.hooks.fire(
                        "SubagentStop",
                        kind,
                        agent_type=kind,
                        agent_id=child.sid,
                        last_assistant_message=result.result,
                        stop_hook_active=False,
                    )
                    a.hooks.fire("TeammateIdle", label, teammate_name=label, team_name=info["team"])
                summary = result.result
                if not hook and not args.get("schema"):
                    summary = f"Agent {label} ({child.sid})\n" + summary
                    if info.get("worktree"):
                        summary += "\nWorktree retained: " + info["worktree"]
                return Output(summary, result.is_error, details=info.copy())
            except BaseException:
                info["status"] = "failed"
                raise
            finally:
                if pane:
                    pane.close()
                if child:
                    child.close()
                    if not hook:
                        a.store.update(child.sid, agent_info=info)

        if background:
            try:
                job = a.jobs.start(a.sid, "agent", args.get("description") or label, execute)
            except KisoError:
                info["status"] = "failed"
                raise
            job.meta.update(agent_id=info["id"], name=label)
            return Output(dumps(job.info()), details=job.info())
        return execute(workflow_job)

    def workflow(self, args, cid):
        if not self.a.policy.visible("Agent"):
            raise Denied("Agent tool required for Workflow")

        def run(job=None):
            def work(item):
                if job and job.cancel.is_set():
                    return {"is_error": True, "result": "Cancelled"}
                call = {
                    **item,
                    "subagent_type": item.get("agent", "general-purpose"),
                    "run_in_background": False,
                }
                call.pop("agent", None)
                if call.get("isolation") and job:
                    raise Denied("Use foreground workflow for worktree creation")
                from .types import Call

                out = self.a.runner.call(Call("Agent", call), workflow_job=job)
                return {"is_error": out.error, "result": clip(out.text, 8000)}

            limit = max(1, min(args.get("parallelism", 4), 8))
            with futures.ThreadPoolExecutor(
                max_workers=limit, thread_name_prefix="workflow"
            ) as pool:
                results = list(pool.map(work, args["steps"]))
            return Output(dumps(results), any(r["is_error"] for r in results))

        if args.get("run_in_background"):
            job = self.a.jobs.start(self.a.sid, "workflow", "Workflow", run)
            return job.info()
        return run()
