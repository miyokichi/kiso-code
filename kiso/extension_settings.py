"""Browser management of skill documents and exact tool preferences."""

from __future__ import annotations

from .catalog import BUILTINS
from .commands import COMMANDS
from .markdown import frontmatter
from .panel_settings import STALE, Notice, _read, confirm, field, filename, flag
from .util import KisoError, clip, digest, dumps, redact
from .work_skills import SKILLS

MAX_SKILL = 256_000


def _origin(e, doc):
    if doc.plugin:
        return "plugin"
    if not doc.path:
        return "bundled"
    for folder in ("skills", "commands"):
        root = e.c.home / folder
        if doc.path.is_relative_to(root) and doc.path.resolve() == doc.path:
            return "user"
    return "project"


def _source(e, doc):
    if not doc.path:
        meta = {**doc.meta, "name": doc.name}
        meta.pop("work-skill", None)
        return f"---\n{dumps(meta, True)}\n---\n{doc.body}\n".encode()
    path = doc.path
    if path.resolve() != path or (doc.plugin and not path.is_relative_to(doc.plugin)):
        raise Notice("リンク先のスキルは表示できません")
    if _origin(e, doc) == "project" and not e.a.policy.readable(path):
        raise Notice("このスキルのファイルには読み取り制限があります")
    raw = _read(path, MAX_SKILL)
    if raw is None:
        raise Notice("ファイルが見つかりません。再読み込みしてください")
    return raw


def _skill_row(e, name, doc, disabled, manual, automatic):
    origin = _origin(e, doc)
    preset = SKILLS.get(name) if origin == "bundled" else None
    enabled = name not in disabled
    return {
        "name": name,
        "title": preset.title if preset else name,
        "description": preset.description if preset else doc.description,
        "origin": origin,
        "enabled": enabled,
        "editable": origin == "user",
        "manual": name in manual and e.a.policy.decision("Skill", {"skill": name}).action != "deny",
        "automatic": name in automatic
        and e.a.policy.decision("Skill", {"skill": name}).action != "deny",
        "group": preset.group if preset else "",
        "trusted": doc.trusted,
    }


def _document(name, obj):
    raw = obj.get("source")
    if not isinstance(raw, str) or "\0" in raw or len(raw.encode()) > MAX_SKILL:
        raise Notice("UTF-8 の SKILL.md を 256 KB 以内で指定してください")
    try:
        meta, body = frontmatter(raw)
    except (ValueError, KisoError, TypeError, IndexError):
        raise Notice("先頭の --- で囲まれた設定を確認してください") from None
    if not isinstance(meta, dict) or not body.strip():
        raise Notice("スキルの指示文を入力してください")
    if meta.get("name", name) != name:
        raise Notice("先頭の設定にある name とスキル名を一致させてください")
    if "hooks" in meta and not isinstance(meta["hooks"], dict):
        raise Notice("hooks の形式を確認してください")
    if any(
        type(meta[k]) is not bool
        for k in ("user-invocable", "disable-model-invocation")
        if k in meta
    ):
        raise Notice("実行の有効・無効は true または false で指定してください")
    if "description" in meta and not isinstance(meta["description"], str):
        raise Notice("説明を文字列で入力してください")
    return raw.encode()


def skills(e, op, obj):
    a = e.a
    ext = a.extensions
    disabled = set(e.c.data.get("disabledSkills", ()))
    if op == "list":
        manual, auto = ext.available(manual=True), ext.available()
        return {
            "items": [
                _skill_row(e, name, doc, disabled, manual, auto) for name, doc in ext.skills.items()
            ],
            "writable": e.writable and not ext.disabled,
            "toolDisabled": not a.policy.visible("Skill"),
        }
    if ext.disabled:
        raise Notice("スキルは起動設定で無効です")
    if op == "reload":
        a.watch.poll(config=True)
        ext.refresh_documents()
        return {"ok": True, "warnings": len(ext.warnings)}
    name = field(obj, "name", 150, required=True)
    doc = ext.skills.get(name)
    new = op == "save" and obj.get("create") is True
    if not new and not doc:
        raise Notice("スキルが見つかりません。一覧を更新してください")
    if op == "toggle":
        if set(e.user.get("disabledSkills", ())) != disabled:
            raise Notice("個人設定以外の制限があるため変更できません")
        if flag(obj, "enabled"):
            disabled.discard(name)
        else:
            disabled.add(name)
        e.set("disabledSkills", sorted(disabled))
        e.save()
        return
    if op == "detail":
        raw = _source(e, doc)
        source = raw.decode("utf-8-sig")
        meta, body = frontmatter(source)
        # Offer the simple form only if it would round-trip the whole document.
        lines = []
        if description := meta.get("description"):
            lines.append("description: " + dumps(description))
        if meta.get("disable-model-invocation"):
            lines.append("disable-model-invocation: true")
        prefix = "---\n" + "\n".join(lines) + "\n---\n" if lines else ""
        return {
            "source": source,
            "simple": source == prefix + body.strip() + "\n",
            "automatic": not meta.get("disable-model-invocation"),
            "summary": meta.get("description", ""),
            "version": digest(raw),
            "location": str(doc.path) if doc.path and not doc.plugin else "",
            "body": body.strip(),
            "description": doc.description,
        }
    if op not in ("save", "delete"):
        raise Notice("操作を選んでください")
    confirm(obj)
    if new:
        if name in COMMANDS or doc:
            raise Notice("同じ名前のスキルやコマンドがあります")
        filename(obj, skill=True)
        path = e.c.home / "skills" / name / "SKILL.md"
        if path.is_symlink() or path.exists():
            raise Notice("同じ名前のスキルが保存されています")
        before = None
    else:
        if _origin(e, doc) != "user":
            raise Notice("個人スキルだけ編集できます。複製して使ってください")
        path = doc.path
        before = _source(e, doc)
        if obj.get("version") != digest(before):
            raise Notice(STALE)
    content = _document(name, obj) if op == "save" else None
    e.stage(path, content, expected=before)
    if op == "delete" and name in disabled and name in e.user.get("disabledSkills", []):
        e.set("disabledSkills", sorted(disabled - {name}))
    try:
        with e.commit():
            ext.refresh_documents()
            if content and (name not in ext.skills or ext.skills[name].path != path):
                raise Notice(
                    "同名のプロジェクトスキルが優先されているか、読み込み上限を超えています"
                )
    except Exception:
        ext.refresh_documents()
        raise


def tools(e, op, obj):
    from .help_ja import TOOLS

    a = e.a
    modes = a.policy.tool_modes
    known = {**BUILTINS, **a.mcp.tools, **{k: t[0] for k, t in a.runner.custom.items()}}
    names = sorted(known.keys() | modes.keys(), key=str.casefold)
    if op == "list":
        ja = dict(line.split("  ", 1) for line in TOOLS.splitlines() if "  " in line)
        available = a.runner.available()
        rows = []
        for name in names:
            mode = modes.get(name, "default")
            mapping = a.mcp.mapping.get(name)
            description = ja.get(name) or getattr(known.get(name), "description", "")
            rows.append(
                {
                    "name": name,
                    "mode": mode,
                    "origin": "mcp"
                    if name.startswith("mcp__")
                    else "builtin"
                    if name in BUILTINS
                    else "custom",
                    "server": mapping[0] if mapping else "",
                    "available": name in available and a.mcp.restriction(name) != "deny",
                    "description": clip(redact(str(description)), 600),
                    "rule": a.mcp.restriction(name) or "",
                    "registered": name in known,
                }
            )
        return {"items": rows, "mode": a.policy.mode}
    if op != "set":
        raise Notice("ツールの操作を選んでください")
    changes = obj.get("changes")
    if not isinstance(changes, dict) or not changes or len(changes) > 1000:
        raise Notice("変更するツールを選んでください")
    updated = dict(modes)
    for name, mode in changes.items():
        if name not in names or mode not in ("default", "ask", "deny"):
            raise Notice("ツール名と設定を確認してください")
        if name == a.options.permission_tool:
            raise Notice("権限確認用のツールは変更できません")
        if mode == "default":
            updated.pop(name, None)
        else:
            updated[name] = mode
    if modes != e.user.get("toolModes", {}):
        raise Notice("個人設定以外のツール制限があるため変更できません")
    e.set("toolModes", updated)
    e.save()
    modes.clear()
    modes.update(updated)
    a.runner.loaded.difference_update(changes)
    a.runner.deferred.clear()
