"""One isolated local Kiso service per conversation. No dependency on the Qt event loop."""

from __future__ import annotations

import copy
import re
import sqlite3
import threading
from functools import lru_cache
from pathlib import Path

from ..cli import configuration, make_options, open_agent
from ..server import create_server
from ..util import KisoError

REOPEN = "別のタブで設定が変更されました。「会話」からこのタブを再読み込みしてください。"


@lru_cache(maxsize=1)
def desktop_html():
    from ..panel import HTML, _asset

    return HTML.replace("</style>", _asset("desktop.css") + "\n</style>", 1).replace(
        "\npoll();\n</script>", "\n" + _asset("desktop.js") + "\npoll();\n</script>", 1
    )


def next_options(source, *, folder=None, resume=None, fork=False):
    """Carry restrictions to each tab. One-shot launch options belong to the first session."""
    ns = copy.copy(source)
    ns.session_id = ns.from_pr = ns.link_pr = ns.metadata = ns.port = None
    ns.latest = ns.init = ns.init_only = ns.maintenance = False
    ns.name = ""
    ns.resume = resume
    ns.fork_session = fork
    ns.allow_account_switch = False
    if folder is not None:
        # Never silently trust a directory just because the previous tab was trusted.
        ns.cwd = str(Path(folder).resolve(strict=True))
        ns.trust_project = ns.dangerously_skip_permissions = False
        ns.add_dir, ns.allow = [], []
        if ns.permission_mode not in ("plan", "dontAsk"):
            ns.permission_mode = "default"
        ns.env_file = None
    return ns


def conversation(store, sid):
    """Export only the user's visible input and replies, not tool calls or raw attachments."""
    lines = []
    for _, _, role, body in store.conversation_texts(sid):
        who = "ユーザー" if role == "user" else "Kiso"
        lines.append(f"## {who}\n\n{body.strip()}")
    title = store.info(sid)["name"] or "会話"
    return "\n\n".join([f"# {title}", *reversed(lines)]) + "\n"


def recent(agent, limit=200):
    """Skip empty launcher sessions and avoid decoding the full session payload."""
    try:
        agent.store.rows("SELECT json_valid('{}')")
        first = (
            "(SELECT CASE WHEN json_valid(m.data) THEN substr(COALESCE("
            "json_extract(m.data,'$.display_text'),json_extract(m.data,'$.text')),1,90) END "
            "FROM messages m WHERE m.sid=s.id AND m.kind='user' ORDER BY m.idx LIMIT 1)"
        )
    except sqlite3.OperationalError:
        first = "NULL"
    rows = agent.store.rows(
        f"SELECT s.id, s.name, s.updated, {first} AS first FROM sessions s WHERE s.root=? "
        "AND s.kind!='agent' AND (s.id=? OR s.name!='' OR EXISTS("
        "SELECT 1 FROM messages WHERE sid=s.id AND kind IN ('user','assistant'))) "
        "ORDER BY s.updated DESC LIMIT ?",
        str(agent.config.root),
        agent.sid,
        limit,
    )
    for row in rows:
        first = row.pop("first")
        title = row["name"] or str(first or "").partition("\n\nAttached file ")[0]
        title = re.sub(r"[\s\x00-\x1f\u202a-\u202e\u2066-\u2069]+", " ", str(title)).strip()
        row["title"] = title[:90] or ("新しい会話" if row["id"] == agent.sid else "無題の会話")
    return rows


class Preferences:
    """A settings change in a sibling tab must not leave outdated tool permissions in use."""

    def __init__(self):
        self.generation = 0
        self.lock = threading.Lock()


class Service:
    """Run initialization, MCP and cleanup off the GUI thread. Never print the bearer URL."""

    def __init__(self, options, preferences):
        self.options = options
        self.preferences = preferences
        self.generation = preferences.generation
        self.stopping = threading.Event()
        self.control = None
        self.url = ""
        self.error = ""
        self.thread = None

    @property
    def stale(self):
        return self.generation != self.preferences.generation

    def check(self):
        if self.stale:
            raise KisoError(REOPEN)

    def changed(self):
        with self.preferences.lock:
            self.preferences.generation += 1
            self.generation = self.preferences.generation

    def start(self, notify):
        self.thread = threading.Thread(target=self.run, args=(notify,), name="Kiso conversation")
        self.thread.start()

    def run(self, notify):
        try:
            ns = self.options
            config = configuration(ns)
            opts = make_options(config, ns)
            opts.partial = True
            with (
                open_agent(config, ns, opts) as agent,
                create_server(agent, ns.port or 0) as server,
            ):
                control = server.control
                control.native = self
                self.control = control
                try:
                    if self.stopping.is_set():
                        return
                    agent.start()
                    self.url = f"http://127.0.0.1:{server.server_port}/#{control.token}"
                    server.timeout = 0.12
                    notify()
                    while not self.stopping.is_set():
                        server.handle_request()
                finally:
                    control.close()
        except Exception as exc:  # noqa: BLE001 - boundary for provider and startup hook errors
            # Provider, hook and command exceptions can contain credentials.
            from ..util import redact

            self.error = (
                redact(str(exc))[:450]
                if isinstance(exc, KisoError)
                else f"起動または終了に失敗しました（{type(exc).__name__}）。設定と保存先を確認してください。"
            )
        finally:
            self.control = None
            notify()

    def stop(self):
        self.stopping.set()
        control = self.control
        if control:
            control.login_cancel.set()
            control.agent.interrupt()
