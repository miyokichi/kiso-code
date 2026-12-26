"""Build named model routes from a small, typed GUI form. No raw config editor."""

from __future__ import annotations

import re
import secrets
from collections import Counter
from dataclasses import replace

from .config import ALIASES, BACKENDS, _cloud_urls
from .mcp_auth import _endpoint
from .panel_settings import Notice, confirm, field, filename, flag
from .providers.discovery import list_models
from .providers.http import ProviderError
from .util import KisoError, dumps, number

CLOUD = {"bedrock", "vertex", "foundry"}
HIDDEN = {"script"}
CUSTOM_AUTH = {"headerEnv", "apiKeyHelper", "awsCredentialExport", "awsSigV4", "headers"}
FORM = {
    "model",
    "backend",
    "baseUrl",
    "region",
    "project",
    "resource",
    "planModel",
    "contextWindow",
    "maxTokens",
    "timeout",
    "retries",
    "temperature",
    "stream",
    "toolFormat",
    "stripThinking",
    "accountId",
}
NUMBERS = {
    "contextWindow": (1024, 100_000_000, True),
    "maxTokens": (1, 100_000_000, True),
    "timeout": (0.01, 86400, False),
    "retries": (0, 10, True),
    "temperature": (0, 2, False),
}


PROFILE_KEY = r"KISO_PROFILE_[A-F0-9]{16}_API_KEY"


def _managed(name):
    return isinstance(name, str) and bool(re.fullmatch(PROFILE_KEY, name))


def _default(c):
    model = c.data.get("model", "")
    if isinstance(model, str):
        prefix = model.partition(":")[0]
        if prefix in c.data.get("profiles", {}) or ":" in model and prefix in BACKENDS:
            return prefix
    return c.data.get("backend") or c.data.get("provider")


def _editable(spec):
    return isinstance(spec, dict) and not (
        CUSTOM_AUTH.intersection(spec) or spec.get("backend") in HIDDEN
    )


def _items(e):
    c, active = e.c, e.a.engine.route
    saved = c.data.get("profiles", {})
    default = _default(c)
    user = e.user.get("profiles", {})
    references = Counter(re.findall(PROFILE_KEY, dumps(e.user)))
    keys = dict.fromkeys([*saved, *e.panel.choices, active.label or active.backend])
    rows = []
    for name in keys:
        if name in HIDDEN:
            continue
        spec = saved.get(name, {})
        owned = name in user and spec == user[name]
        here = name == (active.label or active.backend)
        row = {
            "name": name,
            "active": here,
            "default": default == name,
            "owned": owned,
            "builtin": name not in saved,
            "editable": owned and _editable(spec),
            "selectable": name in e.panel.choices,
            "changed": False,
            "source": "none",
        }
        try:
            r = c.route(backend=name)
            if r.backend in HIDDEN:
                continue
            row.update(
                backend=r.backend,
                model=r.model,
                baseUrl=r.base,
                keyEnv=r.key_env,
                source=c.auth_source(r),
                missing=r.auth_required(),
                changed=here and r != active,
                shareable=owned and _managed(r.key_env) and c.auth_source(r) == ".env",
                removableKey=references[r.key_env] == 1 and c.auth_source(r) == ".env",
                form={
                    **{
                        k: v
                        for k, v in spec.items()
                        if k in FORM and type(v) in (str, int, float, bool)
                    },
                    "model": spec.get("model") or r.model,
                    "backend": r.backend,
                    "baseUrl": r.base,
                    "stream": r.stream,
                },
            )
        except (KisoError, TypeError, ValueError, AttributeError):
            # A broken profile should not hide the rest of the list.
            row.update(unavailable=True, selectable=False, editable=False)
        rows.append(row)
    return {
        "items": sorted(rows, key=lambda v: (not v["active"], not v["default"], not v["owned"])),
        "presets": [
            {"backend": k, "baseUrl": v[0], "keyEnv": v[1], "model": v[2]}
            for k, v in BACKENDS.items()
            if k not in HIDDEN
            and (
                not c.local_models_only
                or k in ("demo", "ollama", "openai", "responses", "anthropic", "gemini")
            )
        ],
        "localOnly": c.local_models_only,
        "envFile": str(e.env) if e.env and e.writable else "",
        "override": bool(c.getenv("KISO_MODEL") or c.getenv("KISO_BACKEND")),
        "current": {"name": active.name, "baseUrl": active.base, "source": c.auth_source(active)},
    }


def _fields(obj, previous, probe):
    kind = field(obj, "backend")
    if kind not in BACKENDS or kind in HIDDEN:
        raise Notice("接続方式を選んでください")
    if previous and ALIASES.get(previous.get("backend"), previous.get("backend")) != kind:
        raise Notice("接続方式を変える場合は複製してください")
    # Preserve advanced local options and restrictions which the form cannot edit.
    fields = {k: v for k, v in previous.items() if k not in FORM}
    fields.update(backend=kind, model=field(obj, "model", required=not probe) or BACKENDS[kind][2])
    for key in ("planModel", "accountId"):
        if value := field(obj, key):
            fields[key] = value
    for key, (lo, hi, integer) in NUMBERS.items():
        raw = obj.get(key)
        if raw not in (None, ""):
            try:
                if (
                    isinstance(raw, bool)
                    or integer
                    and isinstance(raw, float)
                    and not raw.is_integer()
                ):
                    raise ValueError
                fields[key] = number(raw, key, minimum=lo, maximum=hi, integer=integer)
            except (ValueError, KisoError, OverflowError):
                raise Notice(f"{key} は {lo}〜{hi} の範囲で指定してください") from None
    for key in ("stream", "stripThinking"):
        if key in obj:
            fields[key] = flag(obj, key)
    if kind == "ollama" and "contextWindow" in fields:
        fields["options"] = {**fields.get("options", {}), "num_ctx": fields["contextWindow"]}
    fmt = field(obj, "toolFormat") or "native"
    if fmt not in ("native", "hermes", "qwen", "json", "schema"):
        raise Notice("ツールの形式を選んでください")
    if fmt != "native":
        fields["toolFormat"] = fmt
    if kind in CLOUD:
        for key in (
            {"vertex": ("project", "region"), "bedrock": ("region",), "foundry": ("resource",)}
        )[kind]:
            fields[key] = field(obj, key, required=True)
        try:
            base, _ = _cloud_urls(kind, fields, "", lambda key, default="": default)
        except KisoError:
            raise Notice("リージョン、プロジェクト、リソース名を確認してください") from None
    elif kind == "demo":
        return fields
    else:
        # An explicitly cleared URL is never permission to send a key to the
        # vendor default. Only callers that omitted the field use the preset.
        base = field(obj, "baseUrl", 2048).rstrip("/") if "baseUrl" in obj else BACKENDS[kind][0]
        if not base:
            raise Notice("ベース URL を入力してください")
        try:
            _endpoint(base)
        except KisoError:
            raise Notice(
                "HTTPS またはローカルの HTTP を指定し、URL に認証情報や ? や # を含めないでください"
            ) from None
    fields["baseUrl"] = base
    return fields


def _prepare(e, obj, *, probe):
    c = e.c
    name = filename(obj)
    new = obj.get("create") is True
    profiles = c.data.get("profiles", {})
    if new:
        if name in {
            *BACKENDS,
            *ALIASES,
            *profiles,
            *c.data.get("models", {}),
            *e.user.get("profiles", {}),
        }:
            raise Notice("同名の接続先やモデルがあります。別の名前を選んでください")
        previous = {}
    else:
        previous = e.user.get("profiles", {}).get(name)
        if not _editable(previous) or previous != profiles.get(name):
            raise Notice("この接続先は直接変更できません。複製して使ってください")
    spec = _fields(obj, previous, probe)
    kind = spec["backend"]
    base = spec.get("baseUrl", "")
    old = c.route(backend=name) if previous else None
    auth = field(obj, "auth") or ("auto" if new else "keep")
    key = obj.get("apiKey", "")
    if not isinstance(key, str):
        raise Notice("APIキーを確認してください")
    key = key.strip()
    if key and (len(key) > 16384 or not key.isascii() or not key.isprintable() or kind == "demo"):
        raise Notice("APIキーは改行のない半角英数字・記号で入力してください")
    if auth not in ("auto", "none", "keep", "key", "source"):
        raise Notice("認証方法を選んでください")
    if auth == "source":
        source = field(obj, "sourceProfile", required=True)
        original = e.user.get("profiles", {}).get(source)
        if not new or key or not _editable(original) or original != profiles.get(source):
            raise Notice("複製元の認証方法を確認してください")
        route = c.route(backend=source)
        if (
            not _managed(route.key_env)
            or c.auth_source(route) != ".env"
            or (route.backend, route.base) != (kind, base)
            or route.options.get("accountId") != spec.get("accountId")
        ):
            raise Notice("キーは複製元と API 形式・URL・アカウントが同じ場合だけ共有できます")
        spec["apiKeyEnv"] = route.key_env
    elif auth == "keep":
        if not old or key:
            raise Notice("認証方法を選び直してください")
        if old.base != base and (old.key_env or old.key or old.aws_credentials):
            raise Notice(
                "URL が変わるため、以前のキーは引き継げません。認証方法を選び直してください"
            )
    else:
        for k in ("apiKeyEnv", "anonymous", "bearer", "dualAuth"):
            spec.pop(k, None)
        if auth == "key":
            if not key:
                raise Notice("新しい APIキーを入力してください")
            # A generated binding cannot be guessed from another profile name or reused
            # by recreating a deleted profile at a different endpoint.
            var = (
                old.key_env
                if old
                and old.base == base
                and _managed(old.key_env)
                and dumps(e.user).count(old.key_env) == 1
                else f"KISO_PROFILE_{secrets.token_hex(8).upper()}_API_KEY"
            )
            spec["apiKeyEnv"] = var
            if not probe:
                confirm(obj)
                e.change_key(var, key)
        elif key:
            raise Notice("キーを保存する場合は認証方法で「新しいキー」を選んでください")
        elif auth == "none":
            spec.update(apiKeyEnv="", anonymous=True)
        elif kind not in CLOUD and base != BACKENDS[kind][0]:
            raise Notice("独自 URL には専用のキーを入力するか「キーなし」を選んでください")
    copied = replace(
        c,
        data={**c.data, "profiles": {**profiles, name: spec}},
        dotenv=e.dotenv,
        secret_vars=set(c.secret_vars),
    )
    if key and probe:
        copied.environment = {**c.environment, spec["apiKeyEnv"]: key}
    try:
        route = copied.route(backend=name, for_discovery=probe)
    except KisoError:
        if c.local_models_only:
            raise Notice(
                "ローカル限定です。127.0.0.1 または [::1] の URL を指定してください"
            ) from None
        raise Notice("接続先、モデル名、認証方式、モデルの利用制限を確認してください") from None
    return name, spec, route


def _probe(c, route):
    if route.backend in CLOUD:
        raise Notice(
            "この接続方式はモデル一覧の取得に対応していません。モデル ID を指定してください"
        )
    if route.auth_required():
        raise Notice("認証情報がありません。APIキーを入力してください")
    try:
        result = c.filter_models(route, list_models(route.change(timeout=min(route.timeout, 10))))
    except ProviderError as exc:
        if exc.status in (401, 403):
            raise Notice("認証に失敗しました。キーとアクセス権を確認してください") from None
        if exc.status == 404:
            raise Notice(
                "一覧の取得先が見つかりません。ベース URL と API 形式を確認してください"
            ) from None
        if exc.status:
            raise Notice(f"モデル一覧の取得に失敗しました（HTTP {exc.status}）") from None
        raise Notice("接続できません。サーバーの起動、URL、API 形式を確認してください") from None
    ids = [item["id"] for item in result["models"] if not route.key or route.key not in item["id"]]
    return {"models": ids[:1000], "truncated": len(ids) > 1000 or result.get("truncated", False)}


def _remove(e, name, obj):
    confirm(obj)
    user = e.user
    profiles = user.get("profiles", {})
    if name not in profiles:
        raise Notice("個人設定の接続先だけ削除できます")
    references = [
        user.get("backend"),
        user.get("model"),
        user.get("provider"),
        user.get("fallbackModel"),
        *user.get("models", {}).values(),
        *(v.get("planModel") for k, v in profiles.items() if k != name and isinstance(v, dict)),
    ]
    if name in (e.a.engine.route.label, e.a.engine.primary.label):
        raise Notice("別の接続先に切り替えてから削除してください")
    if any(isinstance(v, str) and v.partition(":")[0] == name for v in references):
        raise Notice("既定の接続先や別のモデルの参照を変更してから削除してください")
    e.item("profiles", name, None)
    if obj.get("deleteKey") is True:
        e.remove_key(profiles[name].get("apiKeyEnv"), PROFILE_KEY)
    e.save()


def connections(e, op, obj):
    if op == "list":
        return _items(e)
    e.require_write()
    if op in ("save", "probe"):
        if op == "probe" and obj.get("create") and not obj.get("name"):
            obj = {**obj, "name": "preview_" + secrets.token_hex(5)}
        name, spec, route = _prepare(e, obj, probe=op == "probe")
        if op == "probe":
            return _probe(e.c, route)
        prior = e.user.get("profiles", {}).get(name, {})
        e.item("profiles", name, spec)
        if obj.get("deleteKey") is True and prior.get("apiKeyEnv") != spec.get("apiKeyEnv"):
            confirm(obj)
            e.remove_key(prior.get("apiKeyEnv"), PROFILE_KEY)
        if obj.get("default") is True:
            e.set("backend", name)
            e.drop("model")
        e.save()
        if route.key_env:
            e.c.secret_vars.add(route.key_env)
        return {"ok": True, "name": name, "keyEnv": route.key_env, "missing": route.auth_required()}
    name = field(obj, "name", required=True)
    if op == "default" and name in e.panel.choices and name not in HIDDEN:
        if name not in {*BACKENDS, *e.user.get("profiles", {})}:
            raise Notice("個人設定の接続先を選んでください")
        e.c.route(backend=name)
        e.set("backend", name)
        e.drop("model")
        e.save()
        return
    if op == "delete":
        return _remove(e, name, obj)
    raise Notice("接続先の操作を選んでください")
