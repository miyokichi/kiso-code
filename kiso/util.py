"""Small I/O primitives shared across the command line, storage and tools."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
import tempfile
import uuid
from pathlib import Path
from typing import Any


class KisoError(Exception):
    """An actionable error suitable for display without a traceback."""


class Denied(KisoError):
    pass


class Cancelled(KisoError):
    pass


def uid() -> str:
    return str(uuid.uuid4())


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def dumps(obj: Any, pretty: bool = False) -> str:
    return json.dumps(
        obj,
        ensure_ascii=False,
        allow_nan=False,
        indent=2 if pretty else None,
        separators=None if pretty else (",", ":"),
    )


def number(value, label, *, minimum=0, maximum=1e12, integer=False):
    try:
        n = int(value) if integer else float(value)
    except (TypeError, ValueError, OverflowError):
        raise KisoError(f"Invalid {label}: {value!r}") from None
    if not minimum <= n <= maximum or not math.isfinite(n):
        raise KisoError(f"{label} must be between {minimum} and {maximum}")
    return n


def load_json(value: str | Path | dict, *, label="JSON", limit=4_000_000) -> dict:
    if isinstance(value, dict):
        return value
    try:
        if isinstance(value, str) and value.lstrip().startswith("{"):
            raw = value
        else:
            path = Path(value).expanduser()
            if path.stat().st_size > limit:
                raise KisoError(f"{label} exceeds {limit} bytes")
            raw = path.read_text(encoding="utf-8-sig")
        obj = json.loads(raw)
    except (OSError, ValueError) as e:
        raise KisoError(f"Cannot load {label}: {e}") from e
    if not isinstance(obj, dict):
        raise KisoError(f"{label} must be a JSON object")
    return obj


def secure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def atomic_write(path: Path, data: bytes, *, mode: int | None = None) -> None:
    """Replace after a successful fsync. Never truncate the original in place."""
    if path.is_symlink():
        raise KisoError(f"Refusing to replace a symlink: {path}")
    if path.exists():
        info = path.stat()
        if not stat.S_ISREG(info.st_mode):
            raise KisoError(f"Not a regular file: {path}")
        if mode is None:
            mode = stat.S_IMODE(info.st_mode) & 0o777
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".kiso-write-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            if mode is not None:
                os.chmod(name, mode & 0o777)
            os.fsync(fd)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def save_json(path: Path, data: dict):
    atomic_write(path, (dumps(data, True) + "\n").encode(), mode=0o600)


def clip(text: str, limit=30000) -> str:
    if len(text) <= limit:
        return text
    tail = limit // 4
    return (
        text[: limit - tail]
        + f"\n… [{len(text) - limit} characters omitted] …\n"
        + (text[-tail:] if tail else "")
    )


# Terminal escape sequences must never be interpreted when showing tool output.
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")
_SECRET = re.compile(r"(?i)api[-_]?key|token|credential|authorization|password|secret|cookie")


def terminal(value: Any) -> str:
    return _CONTROL.sub("", str(value))


def printable_path(name: str) -> bool:
    """Permit ideographic spaces in path labels while excluding control characters."""
    return name.replace("\u3000", " ").isprintable()


def sensitive(key: str) -> bool:
    return bool(_SECRET.search(key))


def redact(value):
    if isinstance(value, dict):

        def scrub(k, v):
            name = str(k).lower()
            if name in ("env", "headers") and isinstance(v, dict):
                return {n: "[hidden]" for n in v}
            if (
                sensitive(name)
                and not name.endswith("env")
                and not (name.endswith("tokens") and isinstance(v, (int, float)))
            ):
                return "[hidden]"
            return redact(v)

        return {k: scrub(k, v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, str):
        return re.sub(r"(?i)(bearer\s+|(?:[?&](?:key|token)=))[^&\s]+", r"\1[hidden]", value)
    return value


def split_list(raw) -> list[str]:
    """Split rule lists without splitting spaces/commas inside Tool(...)."""
    if raw is None:
        return []
    if isinstance(raw, (tuple, list)):
        return [rule for item in raw for rule in split_list(item)]
    if not isinstance(raw, str):
        raise KisoError("Expected a string or list of strings")
    out = []
    start = depth = 0
    for i, c in enumerate(raw + ","):
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif not depth and (c.isspace() or c == ","):
            if i > start:
                out.append(raw[start:i])
            start = i + 1
        if depth < 0:
            break
    if depth:
        raise KisoError(f"Unbalanced permission rule: {raw}")
    return out


def safe_name(name: str, label="name") -> str:
    if (
        not isinstance(name, str)
        or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,119}", name)
        or ".." in name
    ):
        raise KisoError(f"Invalid {label}: {name!r}")
    return name


def deep_merge(a: dict, b: dict, *, lists=False) -> dict:
    obj = dict(a)
    for k, v in b.items():
        old = a.get(k)
        if isinstance(v, dict) and isinstance(old, dict):
            obj[k] = deep_merge(old, v, lists=lists)
        elif lists and isinstance(old, list) and isinstance(v, list):
            obj[k] = [*old, *v]
        else:
            obj[k] = v
    return obj
