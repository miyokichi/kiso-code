"""Deterministic, opt-in task routing and session-scoped destination consent."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from .config import loopback_url
from .util import Denied, KisoError

TASKS = ("research", "implementation", "review")
MODES = ("ask", "deny", "allow")
_COMMANDS = {
    "/diagnose": "research",
    "/explain": "research",
    "/test-gen": "implementation",
    "/refactor": "implementation",
    "/fix-ci": "implementation",
    "/perf": "implementation",
    "/a11y": "review",
    "/pr-draft": "review",
    "/review": "review",
    "/ultrareview": "review",
    "/security-review": "review",
}
_ACTION = re.compile(
    r"(?:実装|修正|変更|追加|作成|改善|対応|削除|リファクタリング)(?:し[てろ]|せよ|する|をお願い)|直して|直せ|直す|作って|書いて|\b(?:and|then) (?:fix|edit|implement|update|change|remove)\b",
    re.IGNORECASE,
)
_IMPLEMENT = re.compile(
    r"実装|修正|直し|直せ|直す|変更|追加|作[っ成る]|書い|リファクタ|改善し|対応し|削除|\b(?:implement|fix|build|create|add|edit|modify|refactor|write|patch|remove|update)\b",
    re.IGNORECASE,
)
_REVIEW = re.compile(
    r"レビュー|査読|コードチェック|差分を確認|\b(?:review|audit|critique)\b", re.IGNORECASE
)
_RESEARCH = re.compile(
    r"調べ|調査|探し|検索|確認|要約|説明|教えて|比較|分析|どこ|なぜ|仕組み|\b(?:find|explain|read|locate|research|inspect|summarize|compare|why|where|understand|investigate|analyze)\b",
    re.IGNORECASE,
)


def classify(prompt):
    text = prompt[:2048].strip()
    words = text.split(maxsplit=2)
    if words and words[0] in _COMMANDS:
        return _COMMANDS[words[0]]
    if words[:2] == ["/verify", "--fix"] or _ACTION.search(text):
        return "implementation"
    if _REVIEW.search(text):
        return "review"
    # A topic such as 変更 or 修正 is often a noun in a question.
    if re.match(
        r"^(?:how (?:can|do|to|would)|explain|why|where|find)\b", text, re.IGNORECASE
    ) or re.search(r"調べて|調査して|確認して|説明して|教えて|なぜ|どこ", text):
        return "research"
    if _IMPLEMENT.search(text):
        return "implementation"
    if _RESEARCH.search(text):
        return "research"
    return "default"


def settings(config, ns):
    data = config.data.get("routing", {})
    if not isinstance(data, dict) or not isinstance(data.get("enabled", False), bool):
        raise KisoError("routing must be an object with an optional boolean enabled")
    enabled = ns.auto_route if ns.auto_route is not None else data.get("enabled", False)
    targets = {}
    for kind in TASKS:
        value = getattr(ns, kind + "_model") or data.get(kind)
        if value is not None:
            if not isinstance(value, str) or not value.strip():
                raise KisoError(f"Invalid routing.{kind} model")
            targets[kind] = value
    if enabled and not targets:
        raise KisoError(
            "Choose at least one --research-model, --implementation-model or --review-model"
        )
    if ns.demo or ns.script:
        return {}
    return targets if enabled else {}


def select(a, prompt, kind=None):
    o, e = a.options, a.engine
    if not o.routing or a.parent or a.policy.mode == "plan" or e.temporary or e.custom:
        return
    kind = kind or classify(prompt)
    value = o.routing.get(kind)
    if not value:
        return
    route = a.config.related_route(e.route, value)
    a.config.require_model(route)
    if route == e.route:
        return
    before = a.hooks.fire(
        "PreModelSwitch", route.name, from_model=e.route.name, to_model=route.name
    )
    if before.blocked or (
        before.decision == "ask" and not a.confirm("ModelSwitch", {"model": route.name}, {})
    ):
        raise Denied(before.reason or "Automatic model switch denied")
    e.sharing.ensure(route, "routing", pending=True)
    e.temporary = route
    a.hooks.fire("PostModelSwitch", route.name, from_model=e.route.name, to_model=route.name)
    a.emit(
        {
            "type": "system",
            "subtype": "model_switch",
            "phase": "routing",
            "task": kind,
            "from": e.route.name,
            "model": route.name,
        }
    )


def identity(meta):
    """A change of origin, path, credential variable or account is a new destination."""
    return (
        meta.get("endpoint", "").rstrip("/"),
        meta.get("key_env", ""),
        meta.get("account_id"),
        meta.get("aws_region", ""),
        bool(meta.get("credential_helper")),
    )


class Sharing:
    def __init__(self, agent, route):
        self.a = agent
        self.mode = agent.options.history_policy
        if self.mode not in MODES:
            raise KisoError("history_policy must be ask, deny or allow")
        self.reset(route)

    def reset(self, route):
        previous = self.a.store.info(self.a.sid)["meta"]
        self.source = previous if previous.get("route") else route.metadata()
        self.approved = {identity(self.source)}

    def ensure(self, route, reason, *, pending=False):
        target = identity(route.metadata())
        if target in self.approved or self.mode == "allow" or route.backend in {"demo", "script"}:
            return
        a = self.a
        if (
            not pending
            and not a.store.recent(a.sid, limit=1)
            and not a.store.info(a.sid)["meta"].get("pins")
        ):
            # Select a new initial endpoint. An abandoned default is not consent
            # to send this new conversation back there later.
            self.source = route.metadata()
            self.approved = {target}
            return
        origin = self.source.get("endpoint", "")
        # A missing source URL on an SDK adapter is not permission to go online.
        local = loopback_url(route.base) and (not origin or loopback_url(origin))
        if self.mode == "ask" and local:
            self.approved.add(target)
            return
        destination = urlsplit(route.base).netloc or route.name
        detail = {
            "from": self.source.get("route"),
            "to": route.name,
            "endpoint": route.base,
            "account": route.options.get("accountId"),
            "trigger": reason,
            "includes": "会話履歴、ツール結果、添付ファイル、プロジェクトの指示",
        }
        question = (
            f"{destination} に会話履歴・ファイル内容を送信します。このセッションで許可しますか？"
        )
        if self.mode == "deny" or not a.confirm("ShareHistory", detail, {"reason": question}):
            raise Denied(
                f"History transfer to {destination} blocked. Select the original endpoint or review --history-policy."
            )
        self.approved.add(target)
