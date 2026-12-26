"""User-initiated settings edits for the authenticated loopback panel.

The model never receives a settings tool. Only whitelisted fields leave the
process. The server serializes these operations with turns, scans and probes.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import stat

from . import dotenv
from .util import KisoError, atomic_write, dumps, secure_dir
from .watch import _state

STALE = "設定がほかの画面やファイルで変更されました。一覧を更新してください"
READ_ONLY = "現在の起動設定では個人設定を変更できません"


class Notice(KisoError):
    """Only messages written for the UI may cross this boundary."""


def field(obj, key, limit=512, *, required=False):
    value = obj.get(key, "")
    if (
        not isinstance(value, str)
        or not value.isprintable()
        or len(value) > limit
        or (required and not value.strip())
    ):
        raise Notice("入力欄に空欄、改行、または長すぎる値があります")
    return value.strip()


def flag(obj, key):
    if type(obj.get(key)) is not bool:
        raise Notice("オン・オフを選んでください")
    return obj[key]


def confirm(obj):
    if obj.get("confirmed") is not True:
        raise Notice("内容と影響を確認してから実行してください")


def filename(obj, *, skill=False):
    from .util import safe_name

    name = obj.get("name")
    if skill:
        if (
            not isinstance(name, str)
            or not re.fullmatch(r"\w[\w.-]{0,119}", name)
            or ".." in name
            or len(name.encode()) > 200
        ):
            raise Notice("短いスキル名を指定してください。日本語や英数字、_・-・. が使えます")
    else:
        try:
            name = safe_name(name)
        except KisoError:
            raise Notice("名前は半角英数字か _ で始め、英数字・_・-・. を使ってください") from None
    if name.endswith(".") or re.fullmatch(
        r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name, re.IGNORECASE
    ):
        raise Notice("別の名前を選んでください")
    return name


def _read(path, limit):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise Notice("リンクや通常のファイルではない保存先は使えません")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags | getattr(os, "O_BINARY", 0)), "rb") as f:
        current = os.fstat(f.fileno())
        if not os.path.samestat(info, current) or current.st_nlink != 1:
            raise Notice(STALE)
        data = f.read(limit + 1)
    if len(data) > limit:
        raise Notice("設定ファイルが大きすぎます")
    return data


def _write(path, data):
    if data is None:
        path.unlink(missing_ok=True)
    else:
        atomic_write(path, data, mode=0o600)


@contextlib.contextmanager
def _lock(home):
    # An advisory lock for multiple Kiso windows on the same user directory.
    path = secure_dir(home) / ".panel.lock"
    if path.is_symlink():
        raise Notice(READ_ONLY)
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags, 0o600), "r+b") as lock:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


class Editor:
    """One bounded request. Re-read the user layer, never persist merged project data."""

    def __init__(self, panel):
        self.panel = panel
        self.a = panel.agent
        self.c = c = self.a.config
        self.path = c.home / "settings.json"
        self.env = (c.dotenv.path if c.dotenv else c.root / ".env") if c.env_enabled else None
        self.writable = c.user_settings and not (c.bare or c.safe or c.restricted)
        self.user = {}
        self.pending = {}
        self.changes = {}
        self.original = None
        self.dotenv = c.dotenv
        self.revision = self.version()
        if self.writable:
            self.original = _read(self.path, 4_000_000)
            if self.original is not None:
                self.user = json.loads(self.original.decode("utf-8-sig"))
                if not isinstance(self.user, dict):
                    raise Notice("個人設定の形式を確認してください")

    def version(self):
        files = (_state(self.path), _state(self.env) if self.env else None)
        generation = self.panel.settings_generation
        return hashlib.sha256(repr((generation, files)).encode()).hexdigest()

    def require_write(self):
        if not self.writable:
            raise Notice(READ_ONLY)

    def stage(self, path, data, *, expected=None):
        self.require_write()
        if path != self.env and (not path.is_relative_to(self.c.home) or path.resolve() != path):
            raise Notice("個人設定の外やシンボリックリンクには保存できません")
        if path in self.pending:
            raise Notice("保存先が重複しています")
        self.pending[path] = (expected, data)

    def set(self, key, value, *, effective=None):
        self.require_write()
        self.user[key] = value
        self.changes[key] = value if effective is None else effective

    def drop(self, key):
        self.require_write()
        self.user.pop(key, None)
        self.changes[key] = None

    def item(self, group, name, value):
        user = dict(self.user.get(group, {}))
        live = dict(self.c.data.get(group, {}))
        if user.get(name) != live.get(name):
            raise Notice("別の設定が優先されているため、ここから変更できません")
        for data in (user, live):
            if value is None:
                data.pop(name, None)
            else:
                data[name] = value
        self.set(group, user, effective=live)

    def change_key(self, name, value):
        if self.env is None:
            raise Notice("この起動方法では .env を利用できません")
        if self.c.getenv(name):
            raise Notice("同名の環境変数が優先されています。別の接続名を選んでください")
        if self.env in self.pending:
            old, previous = self.pending.pop(self.env)
        else:
            old = previous = _read(self.env, dotenv.MAX_BYTES)
        text = (previous or b"").decode()
        if "\x00" in text:
            raise Notice(".env の文字コードを確認してください")
        try:
            result = dotenv.rewrite(text, name, value)
        except KisoError as e:
            raise Notice(str(e)) from None
        if old is None and not result:
            return
        self.dotenv = dotenv.EnvFile(
            self.env,
            result.removeprefix("\ufeff"),
            explicit=bool(self.dotenv and self.dotenv.explicit),
        )
        self.stage(self.env, result.encode(), expected=old)

    def remove_key(self, name, pattern):
        if not isinstance(name, str) or not re.fullmatch(pattern, name) or name in dumps(self.user):
            raise Notice("このキーは共有中か、GUI で作成された専用キーではありません")
        self.change_key(name, None)

    def _sync_watch(self, paths):
        watch = self.a.watch
        if watch.initialized:
            for path in paths:
                if path == self.path:
                    watch.settings[path] = ("user_settings", _state(path))
                elif path.suffix == ".md":
                    if path.exists():
                        watch.settings[path] = ("skills", _state(path))
                    else:
                        watch.settings.pop(path, None)

    @contextlib.contextmanager
    def commit(self):
        """Apply related file edits and live settings together or restore prior contents."""
        self.require_write()
        if self.changes:
            raw = (dumps(self.user, True) + "\n").encode()
            if len(raw) > 4_000_000:
                raise Notice("個人設定が大きすぎます")
            self.stage(self.path, raw, expected=self.original)
        c = self.c
        applied = []
        old_data, old_env = c.data, c.dotenv
        with _lock(c.home):
            if self.panel.native:
                self.panel.native.check()
            if self.revision != self.version():
                raise Notice(STALE)
            try:
                for path, (previous, data) in self.pending.items():
                    if path != self.env and path.resolve() != path:
                        raise Notice(STALE)
                    if _read(path, max(1, len(previous or b""))) != previous:
                        raise Notice(STALE)
                    _write(path, data)
                    applied.append(path)
                for path in applied:
                    if path == self.path or path.suffix == ".md" and path != self.env:
                        source = "user_settings" if path == self.path else "skills"
                        hook = self.a.hooks.fire(
                            "ConfigChange", source, source=source, file_path=str(path)
                        )
                        if hook.blocked:
                            raise Notice("ConfigChange フックにより変更が拒否されました")
                c.data = {**old_data, **self.changes}
                for key, value in self.changes.items():
                    if value is None:
                        c.data.pop(key, None)
                c.dotenv = self.dotenv
                yield
            except BaseException:
                c.data, c.dotenv = old_data, old_env
                for path in reversed(applied):
                    previous, data = self.pending[path]
                    if _read(path, max(1, len(data or b""))) == data:
                        _write(path, previous)
                raise
            finally:
                self._sync_watch(applied)
            if self.dotenv:
                self.a.policy.credential_path = self.dotenv.path
            if applied and self.panel.native:
                self.panel.native.changed()

    def save(self):
        with self.commit():
            pass


def dispatch(panel, obj):
    from .connection_settings import connections
    from .extension_settings import skills, tools
    from .mcp_settings import servers
    from .plugin_settings import plugins

    sections = {
        "connections": connections,
        "skills": skills,
        "tools": tools,
        "mcp": servers,
        "plugins": plugins,
    }
    section = obj.get("section")
    operation = obj.get("op", "list")
    if not isinstance(section, str) or section not in sections or not isinstance(operation, str):
        raise Notice("設定の種類を選んでください")
    try:
        editor = Editor(panel)
        if operation != "list" and obj.get("revision") != editor.revision:
            raise Notice(STALE)
        if operation not in {"list", "detail", "probe", "inspect", "catalog"}:
            editor.require_write()
            if any(j["status"] == "running" for j in editor.a.jobs.list(editor.a.sid)):
                raise Notice("バックグラウンド処理の終了後に変更してください")
        result = sections[section](editor, operation, obj)
        if operation == "list":
            return {"revision": editor.revision, "writable": editor.writable, **result}
        if operation not in {"detail", "probe", "inspect", "catalog"}:
            panel.settings_generation = secrets.token_hex(16)
        return result or {"ok": True}
    except Notice:
        raise
    except (
        KisoError,
        OSError,
        ValueError,
        TypeError,
        OverflowError,
        KeyError,
        AttributeError,
        RecursionError,
    ):
        # Exception strings may contain a local command, file contents or a provider body.
        raise Notice(
            "操作に失敗しました。入力内容、ファイル形式と書き込み権限を確認してください"
        ) from None
