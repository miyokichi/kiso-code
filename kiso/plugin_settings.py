"""Preview plugin contents without starting hooks, language servers or MCP."""

from __future__ import annotations

import base64
import re
import secrets
import tempfile
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlsplit

from . import marketplace
from .extensions import Extensions, manifest
from .panel_settings import STALE, Notice, _read, confirm, field, flag
from .util import KisoError, clip, digest, dumps, redact

MAX_ARCHIVE = 5_000_000


def _installed(value):
    if isinstance(value, dict):
        return [p for p, on in value.items() if on]
    return [value] if isinstance(value, str) else list(value)


def _source_id(e, source):
    return digest((e.panel.settings_generation + source).encode())


def _shown(source):
    if source.startswith(("https://", "http://")):
        return "https://" + (urlsplit(source).hostname or "") + "/…"
    return source


def _archive_name(e, source):
    path = Path(source)
    if path.parent == e.c.home / "plugin-archives":
        match = re.fullmatch(r"(.+)-[a-f0-9]{20}\.zip", path.name)
        if match:
            return match[1]
    return ""


def _local_report(e, source):
    if source.startswith(("https://", "http://")):
        raise Notice("リモートの登録はここから読み込めません")
    path = (e.c.cwd / Path(source).expanduser()).resolve()
    checksum = ""
    if _archive_name(e, source):
        raw = _read(Path(source), MAX_ARCHIVE)
        if not raw or not source.endswith("-" + digest(raw)[:20] + ".zip"):
            raise Notice("保管した ZIP が見つからないか、内容が変わっています")
        checksum = digest(raw)
    report, _ = _summary(e, path)
    return {**report, "sha256": checksum}


def _details(ext, source):
    rows = []
    for name, path in ext.plugin_sources.items():
        if path != source:
            continue
        plugin = ext.plugins[name]
        rows.append(
            {
                "name": name,
                "version": clip(str(plugin["version"]), 80),
                "description": clip(redact(str(plugin["description"])), 320),
                "skills": [k for k in ext.skills if k.startswith(name + ":")],
                "agents": [k for k in ext.agents if k.startswith(name + ":")],
                "mcp": [k for k in ext.mcp if k.startswith(name + "_")],
            }
        )
    return rows


def _summary(e, path):
    # Bare suppresses installed plugins and workspace documents. Explicit
    # plugin_dirs are still parsed, and no Agent or transport is constructed.
    c = replace(e.c, bare=True, data={})
    ext = Extensions(c, e.a.policy, plugin_dirs=[str(path)])
    try:
        entries = _details(ext, str(path))
        if (
            not entries
            or ext.warnings
            or any(not manifest(Path(p["path"]))[1].get("name") for p in ext.plugins.values())
        ):
            raise Notice("プラグインの定義またはスキルを確認してください")
        return {
            "entries": entries,
            "hooks": list(ext.hooks),
            "languages": list(ext.lsp),
            "workflows": list(ext.workflows),
            "servers": list(ext.mcp),
        }, digest(
            dumps(
                [ext.hooks, ext.lsp, ext.mcp, {k: (v.body, v.meta) for k, v in ext.skills.items()}]
            ).encode()
        )
    finally:
        ext.close()


def _inspect(e, obj, disabled):
    e.require_write()
    e.panel.plugin_preview = None
    source = field(obj, "source", 4096)
    archive = None
    if obj.get("archive"):
        try:
            archive = base64.b64decode(obj["archive"], validate=True)
        except (ValueError, TypeError):
            raise Notice("ZIP ファイルを選び直してください") from None
    elif source.startswith("https://"):
        from .web import plugin_archive

        confirm(obj)
        if urlsplit(source).query:
            raise Notice("認証情報やクエリのない ZIP の URL を指定してください")
        try:
            archive = plugin_archive(source)
        except KisoError:
            raise Notice(
                "ZIP を取得できません。公開 HTTPS の URL、サイズ、ハッシュを確認してください"
            ) from None
    else:
        if not source or "://" in source:
            raise Notice("プラグインのフォルダー、ZIP、または HTTPS の URL を選んでください")
        path = marketplace.lookup(e.c.data, source, e.c.cwd)
        if path.suffix.lower() == ".zip":
            archive = _read(path, MAX_ARCHIVE)
            if archive is None:
                raise Notice("ZIP が見つかりません。保存場所を確認してください")
        elif not path.is_dir() or not any(
            (path / p).is_file() for p in (".claude-plugin/plugin.json", "plugin.json")
        ):
            raise Notice("plugin.json のあるフォルダーまたは ZIP を指定してください")
    if archive is not None:
        if not 0 < len(archive) <= MAX_ARCHIVE:
            raise Notice("ZIP の上限は 5 MB です")
        with tempfile.TemporaryDirectory(prefix="kiso-preview-") as tmp:
            file = Path(tmp) / "preview.zip"
            file.write_bytes(archive)
            report, fingerprint = _summary(e, file)
        name = report["entries"][0]["name"]
        path = e.c.home / "plugin-archives" / (name + "-" + digest(archive)[:20] + ".zip")
        report["sha256"] = digest(archive)
    else:
        report, fingerprint = _summary(e, path)
    token = secrets.token_urlsafe(24)
    # An update may replace only the exact same collection of plugin names,
    # never a larger bundle or an entry supplied by the project / command line.
    replacing = None
    names = {item["name"] for item in report["entries"]}
    ext = e.a.extensions
    for current in _installed(e.user.get("plugins", [])):
        if (
            current != str(path)
            and current not in map(str, ext.explicit)
            and {n for n, p in ext.plugin_sources.items() if p == current} == names
        ):
            replacing = current
            break
    if not replacing:
        # A disabled archive has no live descriptor. Only examine managed
        # archives with a matching name, never start a plugin to identify it.
        for current in disabled:
            if current == str(path) or _archive_name(e, current) not in names:
                continue
            try:
                saved = _local_report(e, current)
            except (KisoError, OSError, ValueError):
                continue
            if {item["name"] for item in saved["entries"]} == names:
                replacing = current
                break
    e.panel.plugin_preview = (token, path, archive, report, fingerprint, replacing)
    return {
        **report,
        "preview": token,
        "source": str(path),
        "replaces": _shown(replacing) if replacing else "",
        "wasEnabled": bool(replacing and replacing not in disabled),
    }


def _remove_archive(e, source):
    path = Path(source)
    if path.parent == e.c.home / "plugin-archives":
        raw = _read(path, MAX_ARCHIVE)
        if raw and source.endswith("-" + digest(raw)[:20] + ".zip"):
            e.stage(path, None, expected=raw)


def _save(e, active, disabled):
    current = e.c.data.get("plugins", [])
    user = e.user.get("plugins", [])
    if isinstance(current, dict):
        if user and not isinstance(user, dict):
            raise Notice("プラグインの個人設定とプロジェクト設定の形式が異なります")
        own = {**{k: True for k in active}, **{k: False for k in disabled}}
        rest = {k: v for k, v in current.items() if k not in user}
        e.set("plugins", own, effective={**own, **rest})
        e.drop("disabledPlugins")
    else:
        before = _installed(user)
        merged = _installed(current)
        if merged[: len(before)] != before:
            raise Notice("設定の読み込み順が異なります。ほかの設定を確認してください")
        e.set("plugins", active, effective=active + merged[len(before) :])
        e.set("disabledPlugins", disabled)


def _markets(e):
    sources = []
    for name, path in e.c.data.get("marketplaces", {}).items():
        row = {
            "name": name,
            "owned": e.user.get("marketplaces", {}).get(name) == path,
            "plugins": [],
        }
        try:
            key, entries = marketplace.catalog(path)
            if key == name:
                row["plugins"] = [
                    {"name": f"{n}@{name}", "description": clip(redact(p["description"]), 180)}
                    for n, p in entries.items()
                    if p["path"]
                ]
        except (KisoError, ValueError, KeyError, OSError):
            row["error"] = True
        sources.append(row)
    return {"markets": sources}


def plugins(e, op, obj):
    ext = e.a.extensions
    user = e.user.get("plugins", [])
    active = _installed(user)
    before = active.copy()
    disabled = list(e.user.get("disabledPlugins", []))
    if isinstance(user, dict):
        disabled.extend(p for p, on in user.items() if not on)
    visible = list(dict.fromkeys([*ext.plugin_sources.values(), *active, *disabled]))
    ids = {_source_id(e, p): p for p in visible}
    if op == "list":
        rows = []
        for uid, source in ids.items():
            entries = _details(ext, source)
            owned = (source in active or source in disabled) and source not in map(
                str, ext.explicit
            )
            rows.append(
                {
                    "id": uid,
                    "source": _shown(source),
                    "owned": owned,
                    "enabled": bool(entries),
                    "entries": entries,
                    "title": " · ".join(p["name"] for p in entries)
                    or _archive_name(e, source)
                    or Path(_shown(source)).name,
                }
            )
        return {"items": rows, "markets": len(e.c.data.get("marketplaces", {}))}
    e.require_write()
    if op == "detail":
        source = ids.get(obj.get("id"))
        if not source or source not in active + disabled or source in map(str, ext.explicit):
            raise Notice("個人設定のプラグインを選んでください")
        return _local_report(e, source)
    if op == "inspect":
        return _inspect(e, obj, disabled)
    if op == "catalog":
        return _markets(e)
    confirm(obj)
    if op in ("addMarket", "removeMarket"):
        if op == "addMarket":
            path = (
                e.c.cwd / Path(field(obj, "source", 4096, required=True)).expanduser()
            ).resolve()
            name, _ = marketplace.catalog(path)
            if name in e.c.data.get("marketplaces", {}):
                raise Notice("同じ名前のマーケットプレイスが登録済みです")
            e.item("marketplaces", name, str(path))
        else:
            name = field(obj, "name", required=True)
            if name not in e.user.get("marketplaces", {}):
                raise Notice("個人設定のマーケットプレイスだけ解除できます")
            e.item("marketplaces", name, None)
        e.save()
        return
    if op == "install":
        preview = getattr(e.panel, "plugin_preview", None)
        if not preview or preview[0] != obj.get("preview"):
            raise Notice("プラグインの内容をもう一度確認してください")
        _, path, archive, report, fingerprint, replacing = preview
        source = str(path)
        if source in visible:
            raise Notice("登録済みです。一覧から有効化してください")
        if archive is not None:
            existing = _read(path, MAX_ARCHIVE)
            if existing is None:
                e.stage(path, archive)
            elif existing != archive:
                raise Notice(STALE)
        elif _summary(e, path) != (report, fingerprint):
            raise Notice("確認後に内容が変わりました。もう一度確認してください")
        if replacing:
            if obj.get("replace") is not True or replacing not in active + disabled:
                raise Notice("同名のプラグインがあります。更新するか確認してください")
            (active if replacing in active else disabled).remove(replacing)
            _remove_archive(e, replacing)
        (active if flag(obj, "enabled") else disabled).append(source)
    elif op in ("toggle", "delete"):
        source = ids.get(obj.get("id"))
        if not source or source in map(str, ext.explicit) or source not in active + disabled:
            raise Notice("個人設定のプラグインだけ操作できます")
        active = [s for s in active if s != source]
        disabled = [s for s in disabled if s != source]
        if op == "toggle":
            if obj.get("enabled") and _archive_name(e, source):
                _local_report(e, source)
            (active if flag(obj, "enabled") else disabled).append(source)
        else:
            _remove_archive(e, source)
    elif op != "reload":
        raise Notice("操作を選んでください")
    if op != "reload":
        _save(e, active, disabled)
    with e.commit():
        try:
            if op == "reload" or active != before:
                e.a.reload_plugins()
        except KisoError:
            raise Notice(
                "読み込みに失敗しました。同名の登録や、定義・パスを確認してください"
            ) from None
    e.panel.plugin_preview = None
    return {"ok": True, "errors": len(e.a.mcp.failures)}
