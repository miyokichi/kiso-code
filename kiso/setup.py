"""Discover model choices offline. Never inspect key values in the UI."""

from __future__ import annotations

import shlex
import sys
from types import SimpleNamespace

from .config import BACKENDS
from .line_editor import cells, fit
from .util import KisoError, dumps, terminal


def candidates(config):
    result = []
    names = dict.fromkeys([*config.selectable(), *BACKENDS])
    for name in names:
        if name in {"script"}:
            continue
        try:
            r = config.route(backend=name)
            configured = bool(r.key or r.key_helper or r.aws_credentials)
            state = "configured" if configured else "missing" if r.auth_required() else "optional"
            item = {
                "name": name,
                "model": r.model,
                "backend": r.backend,
                "configured": configured,
                "state": state,
                "variable": r.key_env,
                "source": config.auth_source(r),
            }
        except KisoError:
            # Do not leak a private profile or include the raw validation error.
            item = {"name": name, "state": "unavailable", "configured": False, "source": "none"}
        result.append(item)
    return result


def suggestions(config):
    return [c["name"] for c in candidates(config) if c["configured"]]


def first_run(config, route):
    if (
        route.backend != "ollama"
        or route.label
        or config.data.get("backend")
        or config.getenv("KISO_BACKEND")
    ):
        return ""
    selected = suggestions(config)
    if selected:
        return "設定済みの候補  " + " · ".join(selected[:4]) + "   /backend で切替"
    return ""


def column(text, width):
    value = fit(" ".join(terminal(text).split()), width)
    return value + " " * (width - sum(map(cells, value)))


def setup(c, ns):
    from .profiles import manage

    items = candidates(c)
    rows = sorted(
        items,
        key=lambda x: {"configured": 0, "optional": 1, "missing": 2, "unavailable": 3}[x["state"]],
    )
    valid = [item for item in rows if item["state"] in {"configured", "optional"}]
    choices = {item["name"]: item for item in valid}
    target = None
    if ns.prompt:
        if len(ns.prompt) != 2 or ns.prompt[0] != "use":
            raise KisoError("Use kiso setup or kiso setup use BACKEND")
        target = ns.prompt[1]
    try:
        active = c.route(backend=ns.backend)
        selected = active.label or active.backend
    except KisoError:
        selected = None
    if ns.output_format == "text":
        print("Kiso  ·  接続先を選ぶ\n")
        print("番号  " + column("接続先", 18) + column("認証情報", 34) + "モデル")
        for item in rows:
            name = item["name"]
            label = {
                "configured": "設定済み " + item["source"],
                "optional": "キー不要・任意",
                "missing": "未設定 " + item.get("variable", ""),
                "unavailable": "設定の確認が必要",
            }[item["state"]]
            i = str(valid.index(item) + 1) if item in valid else "–"
            print(
                terminal(f"{i:>3}   {column(name, 17)} {column(label, 33)} {item.get('model', '')}")
            )
        print("\n* 接続は行っていません。モデル名と認証の設定のみを確認しました。")
        print(terminal("現在の選択  " + (selected or "未設定")))
        if not target and sys.stdin.isatty() and sys.stdout.isatty():
            try:
                choice = input(
                    "\n既定に保存する番号を入力してください。Enter で設定を維持 › "
                ).strip()
            except EOFError:
                choice = ""
            if choice:
                if not choice.isdecimal() or len(choice) > 4 or not 1 <= int(choice) <= len(valid):
                    raise KisoError("Choose a valid number")
                target = valid[int(choice) - 1]["name"]
    if target:
        if target not in choices:
            raise KisoError("モデルが未設定です。.env と接続先の設定を確認してください。")
        manage(c, SimpleNamespace(prompt=["default", target]))
    recommended = (
        target
        or next((item["name"] for item in rows if item["configured"]), None)
        or selected
        or "demo"
    )
    launch = "uv run kiso --backend " + shlex.quote(recommended)
    if ns.output_format == "text":
        if target:
            print(terminal("ユーザー設定に保存しました  " + target))
        print("\n起動    " + terminal(launch))
        print("設定    .env にキーを記入し、uv run kiso auth status --all で確認")
        print("体験    uv run kiso --demo")
    else:
        print(dumps({"active": selected, "saved": target, "backends": rows, "launch": launch}))
    return 0
