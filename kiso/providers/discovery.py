"""Explicit, read-only discovery. No probes at startup or during tab completion."""

from __future__ import annotations

import http.client
import urllib.error
import urllib.parse
import urllib.request

from .. import __version__
from ..config import BACKENDS, Route
from ..util import KisoError, terminal
from .anthropic import Anthropic
from .gemini import Gemini
from .http import ProviderError, _clean, _http_error, authorized, parse_object, urlopen
from .openai import OpenAI


def _endpoint(route):
    kind = route.backend
    if kind == "anthropic":
        base = route.base if route.base.endswith("/v1") else route.base + "/v1"
        return base + "/models", Anthropic(route).auth(), {"limit": 1000}
    if kind == "gemini":
        return route.base + "/models", Gemini(route).auth(), {"pageSize": 1000}
    if kind in {"openai", "responses", "ollama"}:
        path = "/api/tags" if kind == "ollama" else "/models"
        return route.base + path, OpenAI(route).auth(), {}
    raise KisoError(f"Model listing is unavailable for {kind}. Supply an explicit --model ID.")


def _get(url, headers, r):
    if r.auth_required():
        raise ProviderError(f"Set {r.key_env} for {r.name} or choose another backend")
    try:
        req = urllib.request.Request(
            url,
            headers={
                **headers,
                **r.headers,
                "Accept": "application/json",
                "User-Agent": f"Kiso-Code/{__version__}",
            },
        )
        with urlopen(req, min(30, r.timeout)) as fp:
            body = fp.read(4_000_001)
        if len(body) > 4_000_000:
            raise ProviderError("Model inventory exceeds 4 MB")
        return parse_object(body)
    except urllib.error.HTTPError as e:
        raise _http_error(e, r) from None
    except (OSError, http.client.HTTPException, ValueError, RecursionError) as e:
        raise ProviderError(f"Cannot list models on {r.name}: {_clean(e, r)}") from e


def list_models(route: Route, query: str = ""):
    """List model IDs on the selected origin only. Never follow next-page URLs."""
    kind = route.backend
    if (
        route.key_helper
        and not route.key
        and kind in {"anthropic", "openai", "responses", "ollama", "gemini"}
    ):
        return authorized(route, lambda ready: list_models(ready, query))
    if kind in ("demo", "script"):
        return {
            "active": route.name,
            "models": [{"id": route.model}] if query.casefold() in route.model.casefold() else [],
            "truncated": False,
        }
    url, headers, params = _endpoint(route)
    rows = {}
    seen = set()
    truncated = False
    for _ in range(10):
        page = _get(url + ("?" + urllib.parse.urlencode(params) if params else ""), headers, route)
        models = page.get("models" if kind in ("gemini", "ollama") else "data")
        if not isinstance(models, list):
            raise ProviderError("No models array in server response")
        for m in models:
            if not isinstance(m, dict):
                continue
            key = m.get("id") or m.get("name") or m.get("model")
            if (
                not isinstance(key, str)
                or len(key) > 512
                or not key.strip()
                or terminal(key) != key
                or "\n" in key
            ):
                continue
            if kind == "gemini":
                key = key.removeprefix("models/")
                methods = m.get("supportedGenerationMethods")
                if methods and "generateContent" not in methods:
                    continue
            label = m.get("display_name") or m.get("displayName") or ""
            label = terminal(label)[:256] if isinstance(label, str) else ""
            if query.casefold() not in (key + " " + label).casefold():
                continue
            item = {"id": key}
            if label and label != key:
                item["display_name"] = label
            for attr, source in (
                ("input_tokens", "inputTokenLimit"),
                ("output_tokens", "outputTokenLimit"),
                ("input_tokens", "max_input_tokens"),
                ("output_tokens", "max_tokens"),
                ("bytes", "size"),
            ):
                if type(m.get(source)) is int:
                    item[attr] = m[source]
            rows[key] = item
            if len(rows) >= 4096:
                truncated = True
                break
        cursor = (
            page.get("nextPageToken")
            if kind == "gemini"
            else page.get("last_id")
            if kind == "anthropic" and page.get("has_more")
            else None
        )
        if not cursor or truncated:
            truncated |= bool(page.get("has_more") and not cursor)
            break
        if not isinstance(cursor, str) or cursor in seen or len(cursor) > 2048:
            raise ProviderError("Invalid pagination cursor")
        seen.add(cursor)
        params["pageToken" if kind == "gemini" else "after_id"] = cursor
    else:
        truncated = True
    return {"active": route.name, "models": list(rows.values()), "truncated": truncated}


def inventory(config, route, raw=""):
    raw = raw.strip()
    if not raw:
        return {
            "active": route.name,
            "backends": list(BACKENDS),
            "profiles": config.selectable(),
            "aliases": config.selectable("models"),
        }
    action, _, query = raw.partition(" ")
    if action == "show":
        from ..profiles import summary

        return summary(config.route(backend=query.strip()) if query.strip() else route)
    if action != "list":
        raise KisoError(
            "Use models, models show [PROFILE], or models list [FILTER] to contact this server. "
            "In your shell: kiso models add NAME --backend BACKEND --model ID, models default NAME, models remove NAME"
        )
    config.require_endpoint(route.backend, route.base)
    return config.filter_models(route, list_models(route, query.strip()))
