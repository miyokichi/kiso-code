"""User-only terminal actions. No model or tool can dispatch these commands."""

from __future__ import annotations

import collections
import gc
import getpass
import platform
import shlex
import sys
from dataclasses import replace

from . import __version__
from .config import BACKENDS
from .diagnostics import labels, permission_report
from .jobs import child_env, run_process
from .util import (
    KisoError,
    clip,
    dumps,
    load_json,
    redact,
    safe_name,
    save_json,
    secure_dir,
    terminal,
    uid,
)

ACTIONS = {
    "auto-mode-setup",
    "bug",
    "feedback",
    "heapdump",
    "login",
    "logout",
    "powerup",
    "project",
    "rate-limit-options",
    "schedule",
    "setup-bedrock",
    "setup-vertex",
    "terminal-setup",
    "voice",
}


def credentials(c, route, action):
    if not route.key_env:
        raise KisoError("This profile has no credential variable")
    if c.bare:
        raise KisoError(
            "Bare mode ignores credentials.json. Supply an environment variable instead."
        )
    path = c.home / "credentials.json"
    if path.is_symlink():
        raise KisoError("Refusing linked credentials")
    data = c.credentials()
    key = route.key_env
    if action == "login":
        if not sys.stdin.isatty():
            raise KisoError("Use an environment variable in non-interactive mode")
        value = getpass.getpass(f"API key for {key} (local plaintext file {path}, mode 0600): ")
        if not value.strip():
            raise KisoError("Empty API key")
        data[key] = value.strip()
    elif action == "logout":
        data.pop(key, None)
    else:
        raise KisoError("Use auth status, login or logout")
    secure_dir(c.home)
    save_json(path, data)
    return "Local credentials updated. Environment variables take precedence."


def setup(session, kind, raw):
    a = session.a
    c = a.config
    parts = shlex.split(raw)
    labels = ["profile", "region"] + (["project"] if kind == "vertex" else []) + ["model"]
    if not parts:
        return {
            "usage": f"/setup-{kind} " + " ".join(labels),
            "credential": BACKENDS[kind][1],
            "tip": "Configure the token in the environment. Only the profile is saved.",
        }
    if len(parts) != len(labels):
        raise KisoError(f"Use /setup-{kind} " + " ".join(labels))
    opt = dict(zip(labels, parts))
    key = safe_name(opt.pop("profile"), "profile")
    if key in BACKENDS or key in c.data.get("profiles", {}):
        raise KisoError("Choose a new profile name")
    opt.update(backend=kind, apiKeyEnv=BACKENDS[kind][1])
    profiles = {**c.data.get("profiles", {}), key: opt}
    candidate = replace(c, data={**c.data, "profiles": profiles}).route(backend=key)
    result = {
        "profile": key,
        "endpoint": candidate.base,
        "model": candidate.model,
        "key_configured": bool(candidate.key),
        "variable": candidate.key_env,
        "saved": False,
    }
    if (
        not c.bare
        and not c.safe
        and session._confirm("Save to user settings?\n" + dumps(result, True))
    ):
        path = c.home / "settings.json"
        if path.is_file() and key in load_json(path).get("profiles", {}):
            raise KisoError("Profile already exists on disk")
        c.save_user({"profiles": {key: opt}})
        result["saved"] = True
    c.data["profiles"] = profiles
    result["select"] = "/model " + key
    return result


def timer(session, raw):
    a = session.a
    action, _, rest = raw.partition(" ")
    if action in ("", "list"):
        return list(a.timers.items.values())
    if action in ("delete", "cancel"):
        return a.timers.remove(rest)
    if action == "run" and rest in a.timers.items:
        a.query(a.timers.items[rest]["prompt"], manual=False)
        return
    if action == "update":
        key, _, prompt = rest.partition(" ")
        if key not in a.timers.items or not prompt:
            raise KisoError("Use /schedule update ID PROMPT")
        a.timers.items[key]["prompt"] = prompt
        return a.timers.items[key]
    if action in ("add", "once"):
        words = shlex.split(rest)
        if len(words) >= 2:
            return a.timers.add(" ".join(words[1:]), cron=words[0], recurring=action == "add")
    raise KisoError(
        'Use /schedule add|once "0 9 * * 1-5" PROMPT, list, update ID PROMPT, run ID, or cancel ID'
    )


def diagnostic(session, action, text):
    a = session.a
    if not a.store.persist:
        raise KisoError("Diagnostics export is disabled without session persistence")
    report = {
        "kiso": __version__,
        "platform": platform.system(),
        "python": platform.python_version(),
        "backend": a.engine.route.backend,
        "mode": a.policy.mode,
        "tools": len(a.runner.available()),
        "tasks": len(a.jobs.list(a.sid)),
        "sessions": len(a.store.sessions(a.config.root, -1)),
        "type": action,
    }
    if action == "heapdump":
        # Keep only counts and type names. No repr() of objects or memory contents.
        items = collections.Counter(type(x).__name__ for x in gc.get_objects())
        report.update(gc=gc.get_stats(), tracked_types=dict(items.most_common(80)))
    else:
        report["description"] = clip(redact(text), 8000)
    if not session._confirm("Save a local report? Nothing will be sent.\n" + dumps(report, True)):
        return "Cancelled"
    folder = a.config.home / "reports"
    if folder.is_symlink():
        raise KisoError("Refusing linked report directory")
    secure_dir(folder)
    path = folder / (action + "-" + uid()[:8] + ".json")
    save_json(path, report)
    return {"local_file": str(path), "sent": False}


def voice(session, raw):
    a = session.a
    if raw == "off":
        session.voice_enabled = False
        return "Dictation disabled for this session"
    if raw not in ("", "tap", "once"):
        raise KisoError("Use /voice once or /voice off")
    if raw == "" and not getattr(session, "voice_enabled", True):
        return "Dictation off. Use /voice once for one recording."
    argv = a.config.data.get("voiceCommand")
    if (
        not isinstance(argv, list)
        or not argv
        or not all(isinstance(x, str) for x in argv)
        or a.config.safe
        or a.config.restricted
    ):
        raise KisoError(
            "Configure voiceCommand as a trusted argv array for a local transcription program"
        )
    if not session._confirm("Start the microphone/transcription command?\n" + dumps(argv)):
        return "Cancelled"
    session.voice_enabled = True
    a.cancel.clear()
    rc, text = run_process(
        argv, cwd=a.policy.cwd, env=child_env(a.config), timeout=180, cancel=a.cancel, limit=32000
    )
    text = terminal(text.strip())
    if rc or not text:
        raise KisoError("Transcription failed or returned no text")
    if session._confirm("Send the following transcript to the current model?\n" + text):
        a.query(text, manual=False)
        return
    return "Transcript discarded"


def action(session, name, raw):
    a = session.a
    c = a.config
    r = a.engine.route
    if name in {"login", "logout"}:
        if session.renderer == "fullscreen" and name == "login":
            raise KisoError("Use /tui classic before entering a credential")
        if raw:
            raise KisoError("Never place a key in the prompt. Select a profile using /model first.")
        if not session._confirm(f"{name} for {r.name} using {r.key_env or '(no key)'}?"):
            return "Cancelled"
        answer = credentials(c, r, name)
        key = c.getenv(r.key_env) or c.credentials().get(r.key_env, "")
        a.engine.switch(r.change(key=key))
        return answer
    if name.startswith("setup-"):
        return setup(session, name[6:], raw)
    if name == "project":
        if raw:
            tag = None if raw == "clear" else labels(["project=" + raw])["project"]
            a.store.update(a.sid, project=tag)
        return {"local_project": a.store.info(a.sid)["meta"].get("project"), "root": str(c.root)}
    if name == "schedule":
        return timer(session, raw)
    if name in ("bug", "feedback", "heapdump"):
        return diagnostic(session, name, raw)
    if name == "voice":
        return voice(session, raw)
    if name == "rate-limit-options":
        return {
            "active": r.name,
            "retries": r.retries,
            "fallbacks": [x.name if hasattr(x, "name") else x for x in a.options.fallbacks],
            "profiles": c.selectable(),
            "next": "Wait for the provider's limit to reset or use /model PROFILE. History follows the model.",
        }
    if name == "auto-mode-setup":
        report = permission_report(a)
        report.update(
            classifier_enabled=bool(c.data.get("autoClassifier")),
            environment=c.data.get("autoMode", {}).get("environment", []),
        )
        if not raw:
            report["usage"] = "/auto-mode-setup DESCRIPTION sets environment notes for this session"
            return report
        if c.safe or c.restricted:
            raise KisoError("Classifier disabled")
        if session._confirm(
            "Use this context for the optional auto classifier this session?\n" + raw
        ):
            opt = c.data.setdefault("autoMode", {})
            opt["environment"] = [*opt.get("environment", ["$defaults"]), clip(raw, 3000)]
            report["environment"] = [v for v in opt["environment"] if v != "$defaults"]
        return report
    if name == "terminal-setup":
        if session.renderer == "fullscreen":
            return "Newline: Alt+Enter, Ctrl+G or supported Shift+Enter sequences"
        if not session._readline:
            raise KisoError("readline unavailable. Use a trailing backslash and Enter.")
        # Bind escape sequences in this process only. No terminal config writes.
        for seq in (r"\e[13;2u", r"\e[27;2;13~", r"\e\C-m"):
            session._readline.parse_and_bind('"' + seq + '": "\\\\' + r'\C-m"')
        return "Shift+Enter bindings active in this session where supported. Backslash + Enter also works."
    if name == "powerup":
        lessons = {
            "models": ("/model", r.name, "/models", "/model PROFILE"),
            "review": ("/diff", "/plan 調査内容", "/review", "/rewind"),
            "agents": ("/agents", "/subtask 調査内容", "/tasks", "/notifications"),
            "context": ("/context", "/btw 質問", "/compact 残す情報", "/branch 別案"),
            "keys": ("/keybindings", "/tui fullscreen", "/tui classic"),
        }
        return (
            {"try": lessons[raw]}
            if raw in lessons
            else {"lessons": list(lessons), "start": "/powerup context"}
        )
    raise KisoError("Unknown local action")
