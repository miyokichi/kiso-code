"""Read a bounded, single-line subset of dotenv without exporting variables."""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path

from .util import KisoError

MAX_BYTES = 1024 * 1024
_ENTRY = re.compile(r"[ \t]*(?:export[ \t]+)?([A-Za-z_][A-Za-z_0-9]*)[ \t]*=(.*)")


def _quoted(text, quote):
    """Return the literal value and suffix, or None for a missing closing quote."""
    result = []
    i = 0
    while i < len(text):
        char = text[i]
        if char == quote:
            return "".join(result), text[i + 1 :].lstrip(" \t")
        if char == "\\" and i + 1 < len(text) and text[i + 1] in (quote, "\\"):
            i += 1
            char = text[i]
        result.append(char)
        i += 1
    return None


def _entries(text):
    # Other apps may keep multiline strings in a shared .env. Never interpret
    # their contents as another credential, even if they contain KEY=value.
    continuation = None
    for number, line in enumerate(re.split(r"\r\n?|\n", text), 1):
        if continuation:
            if _quoted(line, continuation) is not None:
                continuation = None
            continue
        match = _ENTRY.fullmatch(line)
        if not match:
            continue
        raw = match[2].strip(" \t")
        if raw.startswith(("'", '"')):
            parsed = _quoted(raw[1:], raw[0])
            if parsed is None:
                continuation = raw[0]
                value = None
            else:
                value, tail = parsed
                if tail and not tail.startswith("#"):
                    value = None
        elif raw.startswith("#"):
            value = ""
        else:
            value = re.split(r"(?<=[ \t])#", raw, maxsplit=1)[0].rstrip(" \t")
        yield match[1], (number, value)


def _read(path):
    """Never wait for a pipe, follow the final symlink, or read a device."""
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
        raise KisoError("Expected a regular .env file without symbolic or hard links")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags | getattr(os, "O_BINARY", 0)), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not os.path.samestat(before, info) or info.st_nlink != 1:
            raise KisoError("The .env file changed while opening it")
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise KisoError("The .env file must be at most 1 MiB")
    if b"\0" in data:
        raise KisoError("Expected a UTF-8 text .env file")
    return data.decode("utf-8-sig")


class EnvFile:
    """A per-config snapshot. Only credential consumers look up names here."""

    def __init__(self, path, text, *, explicit):
        self.path = path
        self.explicit = explicit
        self._entries = dict(_entries(text))

    def get(self, name, default=None):
        if name not in self._entries:
            return default
        number, value = self._entries[name]
        if value is None or len(value) > 16384 or not value.isascii() or not value.isprintable():
            raise KisoError(
                f"Invalid .env credential on line {number}. Use one printable ASCII line "
                "of at most 16384 characters."
            )
        return value or default

    @classmethod
    def load(cls, root, selection, warnings):
        if selection is False:
            return None
        explicit = selection is not None
        if explicit and (not isinstance(selection, (str, os.PathLike)) or not selection):
            raise KisoError("env_file must be a path, False or None")
        path = Path(selection).expanduser() if explicit else root / ".env"
        path = path.parent.resolve() / path.name
        try:
            return cls(path, _read(path), explicit=explicit)
        except FileNotFoundError:
            if explicit:
                raise KisoError("Cannot find the specified --env-file") from None
        except (OSError, UnicodeError, KisoError) as exc:
            message = str(exc) if isinstance(exc, KisoError) else "Cannot read .env as UTF-8 text"
            if explicit:
                raise KisoError(message) from None
            warnings.append(f"Ignoring .env. {message}")
        return None


def rewrite(text, name, value):
    """Change exactly one single-line binding, without interpreting other variables."""
    if not re.fullmatch(r"[A-Za-z_]\w*", name, re.ASCII):
        raise KisoError("APIキーの変数名を確認してください")
    if value is not None and (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 16384
        or not value.isascii()
        or not value.isprintable()
    ):
        raise KisoError("APIキーは改行のない半角英数字・記号で入力してください")
    source = text.removeprefix("\ufeff")
    matches = [entry for key, entry in _entries(source) if key == name]
    if len(matches) > 1 or any(old is None for _, old in matches):
        raise KisoError(".env の同名の変数が重複しているか、複数行にまたがっています")
    ending = "\r\n" if "\r\n" in source else "\n"
    if value is not None:
        escaped = value.replace("\\", "\\\\").replace("'", "\\'")
        line = f"{name}='{escaped}'"
    if matches:
        index = (matches[0][0] - 1) * 2
        parts = re.split(r"(\r\n?|\n)", source)
        if value is None:
            del parts[index : index + 2]
        else:
            parts[index] = line
        updated = "".join(parts)
    elif value is not None:
        separator = "" if not source or source.endswith(("\n", "\r")) else ending
        updated = source + separator + line + ending
    else:
        return text
    # Fail closed if an unclosed multiline value would swallow the new key.
    if dict(_entries(updated)).get(name, (None, None))[1] != value:
        raise KisoError(".env の閉じていない引用符を確認してください")
    result = text[: len(text) - len(source)] + updated
    if len(result.encode()) > MAX_BYTES:
        raise KisoError(".env の上限は 1 MiB です")
    return result
