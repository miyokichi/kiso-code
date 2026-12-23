"""Model selection guard shared by discovery, adapters and delegated requests."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from .util import Denied, KisoError

FAMILIES = {"opus", "sonnet", "haiku", "fable"}
CLAUDE_APIS = {"anthropic", "bedrock", "vertex", "foundry"}
POLICY_KEYS = {
    "availableModels",
    "deniedModels",
    "availableModelsMatch",
    "enforceAvailableModels",
    "modelOverrides",
}
_FAMILY = r"(opus|sonnet|haiku|fable)"
_VERSION = r"(\d{1,3})(?:[-.](\d{1,3}))?"
_SUFFIX = r"(?:[-@](\d{8}))?(?:-v\d+(?::\d+)?)?(?:\[1m\])?"
_MODERN = re.compile(r"claude-" + _FAMILY + "-" + _VERSION + _SUFFIX)
_LEGACY = re.compile(r"claude-" + _VERSION + "-" + _FAMILY + _SUFFIX)
_PROVIDER = re.compile(r"^(?:(?:global|us|eu|jp|au|apac|ca|in)\.)?anthropic\.")


@dataclass(frozen=True)
class Version:
    family: str
    major: int
    minor: int | None
    date: str | None


@lru_cache(maxsize=2048)
def version(name: str) -> Version | None:
    native = _PROVIDER.sub("", name.lower())
    if match := _MODERN.fullmatch(native):
        family, major, minor, date = match.groups()
    elif match := _LEGACY.fullmatch(native):
        major, minor, family, date = match.groups()
    else:
        return None
    return Version(family, int(major), int(minor) if minor else None, date)


def _entries(data, key):
    entries = data.get(key, [])
    if not isinstance(entries, list) or not all(
        isinstance(entry, str) and entry.strip() == entry and entry.isprintable() and entry
        for entry in entries
    ):
        raise KisoError(f"{key} must be an array of nonempty model names")
    return tuple(dict.fromkeys(entries))


def _matches(rule, name, *, exact=False, deny=False):
    if rule == name:
        return True
    wanted, actual = version(rule), version(name)
    if rule in FAMILIES:
        return bool(actual and actual.family == rule)
    if wanted and actual:
        if (wanted.family, wanted.major) != (actual.family, actual.major):
            return False
        if not deny and wanted.date and wanted.date != actual.date:
            return False
        if wanted.minor is None and not exact and not wanted.date:
            return True
        return (wanted.minor or 0) == (actual.minor or 0)
    if exact or deny or wanted or actual:
        return False
    # Never let the prefix "gpt-4" match "gpt-40" or a different Ollama tag.
    return name.startswith((rule + "-", rule + "."))


class _List:
    def __init__(self, data):
        self.denied = _entries(data, "deniedModels")
        allowed = _entries(data, "availableModels")
        mode = data.get("availableModelsMatch", "prefix")
        if mode not in ("prefix", "exact"):
            raise KisoError("availableModelsMatch must be prefix or exact")
        if not isinstance(data.get("enforceAvailableModels", True), bool):
            raise KisoError("enforceAvailableModels must be a boolean")
        self.exact = mode == "exact"
        # An explicit Sonnet version narrows an otherwise broad "sonnet" entry.
        narrow = {v.family for entry in allowed if (v := version(entry))}
        self.allowed = (
            tuple(e for e in allowed if e not in narrow) if "availableModels" in data else None
        )


class ModelPolicy:
    """Match resolved model IDs, including deployments with an opaque name.

    Restrictions on a profile can narrow the global set. Never use a fallback
    just because the requested model failed a local permission check.
    """

    def __init__(self, data, backend=None, profile=None):
        self.checks = []
        self.overrides = {}
        for i, settings in enumerate((data, profile or {})):
            if not POLICY_KEYS.intersection(settings):
                continue
            self.checks.append(_List(settings))
            overrides = settings.get("modelOverrides", {})
            if not isinstance(overrides, dict):
                raise KisoError("modelOverrides must map model IDs to deployment names")
            for source, target in overrides.items():
                if (
                    not isinstance(source, str)
                    or not version(source)
                    or not source.startswith("claude-")
                ):
                    raise KisoError("modelOverrides keys must be versioned Claude model IDs")
                if (
                    not isinstance(target, str)
                    or not target
                    or not target.isprintable()
                    or target.strip() != target
                ):
                    raise KisoError("Expected a nonempty deployment name in modelOverrides")
                if i or backend in CLAUDE_APIS:
                    self.overrides[source] = target
        self.reverse = {}
        for source, target in self.overrides.items():
            if target in self.overrides and self.overrides[target] != target:
                raise KisoError("Chained modelOverrides are ambiguous")
            if target in self.reverse and self.reverse[target] != source:
                raise KisoError("Map each deployment name to a single model")
            self.reverse[target] = source

    def blocked_by(self, model):
        mapped = self.reverse.get(model, model)
        names = (model,) if model == mapped else (model, mapped)
        for check in self.checks:
            if any(_matches(r, n, deny=True) for r in check.denied for n in names):
                return "deniedModels"
            if check.allowed is not None and not any(
                _matches(r, n, exact=check.exact) for r in check.allowed for n in names
            ):
                return "availableModels"
        return None

    def require(self, model):
        if key := self.blocked_by(model):
            raise Denied(f"Model {model!r} is blocked by {key}. Select a permitted model.")
