"""Typed MCP registration, transport controls and browser OAuth."""

from __future__ import annotations

import re
import secrets
from urllib.parse import urlsplit

from .mcp import configs
from .mcp_auth import OAuth, _endpoint, has_header
from .panel_settings import Notice, confirm, field, filename, flag
from .util import KisoError, number

HTTP = {"http", "streamable-http", "streamableHttp", "sse"}
MCP_TOKEN = r"KISO_MCP_[A-F0-9]{16}_TOKEN"
RESERVED_HEADERS = {
    "host",
    "content-length",
    "transfer-encoding",
    "cookie",
    "connection",
    "proxy-authorization",
    "upgrade",
    "mcp-session-id",
    "mcp-protocol-version",
}
# Only references are round-tripped. Older inline secrets are never sent to a tab.
REFERENCE = re.compile(r"(?:Bearer )?\$\{[A-Za-z_][A-Za-z0-9_]*\}")
PRIVATE = re.compile(
    r"(?i)(?:api[_-]?key|bearer|authorization|password|token|secret|cookie|://[^/]*@|\?[^ ]+=|^sk-)"
)


def _kind(cfg):
    return cfg.get("type", "http" if "url" in cfg else "stdio")


def _owned(e, name):
    saved = e.user.get("mcpServers", {}).get(name)
    if (
        not isinstance(saved, dict)
        or saved != e.c.data.get("mcpServers", {}).get(name)
        or e.a.options.strict_mcp
        or name in e.a.mcp.managed
    ):
        return False
    current = e.a.mcp.servers.get(name, {})
    return {**current, "disabled": None} == {**saved, "disabled": None}


def _form(spec):
    kind = _kind(spec)
    data = {"timeout": spec.get("timeout", 30)}
    if type(data["timeout"]) not in (int, float):
        return None
    if kind in HTTP:
        try:
            data["url"] = _endpoint(spec.get("url"))
        except KisoError:
            return None
        data["type"] = "sse" if kind == "sse" else "http"
        oauth = spec.get("oauth", {})
        if not isinstance(oauth, dict):
            return None
        if isinstance(oauth.get("clientId"), str):
            data["clientId"] = oauth["clientId"]
        if isinstance(oauth.get("callbackPort"), int):
            data["callbackPort"] = oauth["callbackPort"]
        mapping = spec.get("headers", {})
    elif kind == "stdio":
        data.update(
            type=kind,
            command=spec.get("command", ""),
            args=spec.get("args", []),
            cwd=spec.get("cwd", ""),
        )
        if not isinstance(data["args"], list) or any(
            not isinstance(v, str) or PRIVATE.search(v) or not v.isprintable()
            for v in [data["command"], data["cwd"], *data["args"]]
        ):
            return None
        mapping = spec.get("env", {})
    else:
        return None
    data["refs"] = {}
    if not isinstance(mapping, dict):
        return None
    for k, v in mapping.items():
        if not isinstance(v, str) or not REFERENCE.fullmatch(v):
            return None
        data["refs"][k] = v
    return data


def _list(e):
    a = e.a
    rows = []
    for name, state in a.mcp.status().items():
        spec = a.mcp.servers[name]
        owned = _owned(e, name)
        template = _form(spec)
        kind = _kind(spec)
        binding = e.user.get("mcpTokens", {}).get(name)
        oauth = kind in HTTP and not binding and not has_header(spec) and template is not None
        origin = "user" if owned else "plugin" if name in a.extensions.mcp else "external"
        rows.append(
            {
                "name": name,
                "type": kind,
                "origin": origin,
                "owned": owned,
                "editable": bool(owned and template),
                "form": template if owned else None,
                "endpoint": template.get("url") or template.get("command") if template else "",
                "enabled": not spec.get("disabled"),
                "status": state["status"],
                "tools": state["tools"],
                "oauth": oauth,
                "prompts": [k for k, v in a.mcp.prompts.items() if v[0] == name],
                "bearer": bool(binding),
                "mutable": e.writable and name not in a.mcp.managed and not e.a.options.strict_mcp,
            }
        )
    return {"items": rows, "writable": e.writable and not a.options.strict_mcp}


def _refs(obj, kind):
    refs = obj.get("refs", {})
    if not isinstance(refs, dict) or len(refs) > 64:
        raise Notice("ヘッダーと環境変数は合計 64 件以内で指定してください")
    for key, value in refs.items():
        valid = r"[A-Za-z_][A-Za-z_0-9]*" if kind == "stdio" else r"[A-Za-z0-9_-]+"
        if (
            not re.fullmatch(valid, key)
            or kind != "stdio"
            and key.lower() in RESERVED_HEADERS
            or not isinstance(value, str)
            or not REFERENCE.fullmatch(value)
        ):
            raise Notice(
                "値には起動時の環境変数を \u0024{NAME} または Bearer \u0024{NAME} の形で指定してください"
            )
    return refs


def _new(e, name, obj, old):
    kind = field(obj, "type")
    enabled = flag(obj, "enabled")
    if kind not in ("stdio", "sse", "http"):
        raise Notice("接続方式を選んでください")
    if old and not _form(old):
        raise Notice("保護された設定を含みます。別名で新規登録してください")
    cfg = {
        k: v
        for k, v in old.items()
        if k
        not in {
            "type",
            "url",
            "command",
            "args",
            "env",
            "headers",
            "cwd",
            "oauth",
        }
    }
    try:
        timeout = number(obj.get("timeout", 30), "timeout", minimum=0.1, maximum=1200)
    except KisoError:
        raise Notice("タイムアウトは 0.1〜1200 秒で指定してください") from None
    cfg.update(type=kind, disabled=not enabled, timeout=timeout)
    refs = _refs(obj, kind)
    if kind == "stdio":
        args = obj.get("args", [])
        if (
            not isinstance(args, list)
            or len(args) > 256
            or any(not isinstance(v, str) or len(v) > 4096 or not v.isprintable() for v in args)
        ):
            raise Notice("引数は 1 行に 1 つずつ、256 件まで指定してください")
        cfg.update(command=field(obj, "command", 4096, required=True), args=args, env=refs)
        if cwd := field(obj, "cwd", 4096):
            cfg["cwd"] = cwd
        if not _form(cfg):
            raise Notice("コマンドや引数に認証情報を含めず、環境変数の参照を使ってください")
    else:
        try:
            address = _endpoint(field(obj, "url", 4096, required=True))
        except KisoError:
            raise Notice(
                "クエリや認証情報を含まない HTTPS またはローカル HTTP の URL を指定してください"
            ) from None
        cfg.update(url=address, headers=refs)
    binding = e.user.get("mcpTokens", {}).get(name)
    auth = obj.get("auth", "keep" if binding else "auto")
    if auth == "keep":
        if not binding or binding.get("url") != cfg.get("url") or has_header(cfg):
            raise Notice("接続先が変わるため、以前のトークンは引き継げません")
    elif auth == "token":
        if kind == "stdio" or has_header(cfg):
            raise Notice("認証方法は 1 つだけ指定してください")
        key = (
            binding["keyEnv"]
            if binding
            and binding["url"] == cfg["url"]
            and re.fullmatch(MCP_TOKEN, binding.get("keyEnv", ""))
            else f"KISO_MCP_{secrets.token_hex(8).upper()}_TOKEN"
        )
        e.change_key(key, field(obj, "token", 16384, required=True))
        e.item("mcpTokens", name, {"url": cfg["url"], "keyEnv": key})
    elif auth == "auto":
        if binding:
            e.item("mcpTokens", name, None)
        if kind in HTTP and not has_header(cfg):
            options = dict(old.get("oauth", {})) if old.get("url") == cfg["url"] else {}
            for k in ("clientId", "callbackPort"):
                options.pop(k, None)
            if client := field(obj, "clientId"):
                options["clientId"] = client
            if obj.get("callbackPort"):
                options["callbackPort"] = number(
                    obj["callbackPort"], "port", maximum=65535, integer=True
                )
            if options:
                cfg["oauth"] = options
    else:
        raise Notice("認証方法を選んでください")
    if binding and obj.get("deleteKey") is True and auth != "keep":
        old_key = binding.get("keyEnv")
        if e.user.get("mcpTokens", {}).get(name, {}).get("keyEnv") != old_key:
            e.remove_key(old_key, MCP_TOKEN)
    return cfg


def _connect(mcp, name):
    try:
        mcp.toggle(name, True)
    except KisoError:
        # Keep failed registrations editable. Never surface raw stderr/HTTP errors.
        pass
    return {"ok": True, "status": mcp.status()[name]["status"]}


def _oauth(e, name, spec, op):
    if (
        _kind(spec) not in HTTP
        or has_header(spec)
        or not _form(spec)
        or name in e.c.data.get("mcpTokens", {})
    ):
        raise Notice("このサーバーの認証方式では OAuth を利用できません")
    auth = OAuth(e.c.home, name, spec)
    mcp = e.a.mcp
    if op == "logout":
        mcp.disconnect(name)
        result = auth.logout()
        return {"ok": True, "revocation": result["revocation"]}
    panel = e.panel

    def display(link):
        parsed = urlsplit(link)
        if parsed.scheme not in ("https", "http") or parsed.username or parsed.password:
            raise Notice("この認証先は開けません")
        with panel.lock:
            panel.login_link = link

    if spec.get("disabled"):
        raise Notice("サーバーを有効にしてからログインしてください")
    try:
        auth.login(display=display, timeout=180, cancelled=panel.login_cancel.is_set)
    except KisoError:
        if panel.login_cancel.is_set():
            raise Notice("ログインを中止しました") from None
        raise Notice(
            "ログインできませんでした。OAuth 対応状況とクライアント ID を確認してください"
        ) from None
    return _connect(mcp, name)


def servers(e, op, obj):
    if op == "list":
        return _list(e)
    if e.a.options.strict_mcp:
        raise Notice("起動時に指定された MCP だけ利用できます")
    name = filename(obj)
    mcp = e.a.mcp
    current = mcp.servers.get(name)
    new = op == "save" and obj.get("create") is True
    if new and (current is not None or name in e.c.data.get("mcpServers", {})):
        raise Notice("同名の MCP サーバーがあります")
    if not new and current is None or name in mcp.managed:
        raise Notice("管理対象のサーバーを選んでください")
    confirm(obj)
    if op in ("login", "logout"):
        return _oauth(e, name, current, op)
    if op == "reconnect":
        if current.get("disabled"):
            raise Notice("有効にしてから再接続してください")
        return _connect(mcp, name)
    if op == "disconnect":
        mcp.disconnect(name)
        return
    owned = _owned(e, name)
    if op == "toggle" and not owned:
        if flag(obj, "enabled"):
            return _connect(mcp, name)
        mcp.toggle(name, False)
        return
    if not new and not owned:
        raise Notice("個人設定のサーバーだけ編集・削除できます")
    old = e.user.get("mcpServers", {}).get(name, {})
    if op == "save":
        cfg = _new(e, name, obj, old)
    elif op == "toggle":
        cfg = {**old, "disabled": not flag(obj, "enabled")}
    elif op == "delete":
        cfg = None
        if binding := e.user.get("mcpTokens", {}).get(name):
            e.item("mcpTokens", name, None)
            if obj.get("deleteKey") is True:
                e.remove_key(binding.get("keyEnv"), MCP_TOKEN)
    else:
        raise Notice("操作を選んでください")
    e.item("mcpServers", name, cfg)
    with e.commit():
        final = configs(e.c, e.a.options.mcp_configs, e.a.extensions.mcp)
        if final.get(name) != cfg:
            raise Notice("別の設定やプラグインで同名のサーバーが使われています")
    mcp.disconnect(name)
    if old.get("url") and (
        not cfg or old["url"] != cfg.get("url") or old.get("oauth") != cfg.get("oauth")
    ):
        try:
            OAuth(e.c.home, name, old).logout(revoke=False)
        except KisoError:
            pass
    if cfg is None:
        mcp.servers.pop(name, None)
        return
    mcp.servers[name] = cfg
    if not cfg["disabled"]:
        return _connect(mcp, name)
    return {"ok": True, "status": "disabled"}
