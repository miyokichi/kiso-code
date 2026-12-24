"""Literal @file references and strict, one-based excerpts shared by all front ends."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .files import MAX_OUTPUT, _bytes, _decode, _mime
from .types import Output
from .util import KisoError, printable_path

MAX_LINES = 400
_TOKEN = re.compile(r'(?<!\S)@(?:"([^"\n]+)"([^\s]*)|([^"\s][^\s]*))')
_RANGE = re.compile(r"#L([1-9][0-9]{0,8})(?:-L?([1-9][0-9]{0,8}))?")
# A line selector split off by Japanese input or a pasted line break must
# not leave a valid whole-file mention behind.
_DETACHED = re.compile(r"\s+[#＃](?:[LＬ]|[lｌ](?=\d))")
_TRAILING = ".,;:!?)]}。、，．！？：；」』）］】"


@dataclass(frozen=True)
class Reference:
    path: str
    first: int | None = None
    last: int | None = None

    @property
    def suffix(self):
        if self.first is None:
            return ""
        return f"#L{self.first}" + (f"-L{self.last}" if self.last != self.first else "")

    @property
    def token(self):
        name = self.path
        if not name or '"' in name or not printable_path(name):
            raise KisoError("This path cannot be inserted as an @file reference")
        if any(c.isspace() for c in name) or "#L" in name or name[-1] in _TRAILING:
            name = f'"{name}"'
        return f"@{name}{self.suffix}"

    def arguments(self, path):
        args = {"file_path": str(path)}
        if self.first is not None:
            args.update(offset=self.first, limit=self.last - self.first + 1)
        return args


def _parse(name, suffix):
    if not suffix:
        return Reference(name)
    match = _RANGE.match(suffix)
    tail = suffix[match.end() :] if match else suffix
    if not match or not name or (tail.rstrip(_TRAILING) and not re.match(r"[ぁ-ゖ、。！？]", tail)):
        raise KisoError("行の範囲は @file#L3 または @file#L3-L8 の形式で指定してください")
    first, last = int(match[1]), int(match[2] or match[1])
    if not 1 <= last - first + 1 <= MAX_LINES:
        raise KisoError(f"開始行から終了行までを 1〜{MAX_LINES} 行で指定してください")
    return Reference(name, first, last)


def references(prompt):
    """Quoted names are literal. A broken range must never turn into a whole-file read."""
    for match in _TOKEN.finditer(prompt):
        quoted, suffix, raw = match.groups()
        if _DETACHED.match(prompt, match.end()):
            raise KisoError("ファイル名と行指定の間に空白を入れず、@file#L3 と書いてください")
        if quoted is not None:
            if not suffix.startswith("#L"):
                if "#" in suffix:
                    raise KisoError('引用符の後に行を指定します。例  @"file name"#L3-L8')
                if suffix.rstrip(_TRAILING) and not re.match(r"[ぁ-ゖ、。！？]", suffix):
                    continue
                suffix = ""
            yield _parse(quoted, suffix)
        else:
            name, marker, lines = raw.partition("#L")
            yield _parse(name, marker + lines)


def source_lines(path):
    raw = _bytes(path)
    if path.suffix.lower() == ".ipynb" or _mime(raw):
        raise KisoError("行指定はテキストファイルでのみ使用できます")
    # Match editors and AST line numbers, including files with CRLF and form feeds.
    lines = _decode(raw).replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if not lines[-1]:
        lines.pop()
    return lines


def excerpt(path, first, count, *, budget=MAX_OUTPUT):
    """Read exactly the selected text without granting a full-file write baseline."""
    return _slice(path, source_lines(path), first, count, budget)


def preview(path, name, first, last, *, budget=MAX_OUTPUT):
    """Preview the same lines that an explicit @reference would send."""
    if type(first) is not int or first < 1 or last is not None and type(last) is not int:
        raise KisoError("行番号は正の整数で指定してください")
    lines = source_lines(path)
    if not lines:
        raise KisoError("空のファイルです")
    if last is None:
        last = min(len(lines), first + 19)
    output = _slice(path, lines, first, last - first + 1, budget)
    return {
        "text": output.text,
        "lines": len(lines),
        "first": first,
        "last": last,
        "tokens": round(len(output.text.encode()) / 3.4),
        "reference": Reference(name, first, last).token,
    }


def _slice(path, lines, first, count, budget):
    if type(first) is not int or type(count) is not int or first < 1 or not 1 <= count <= MAX_LINES:
        raise KisoError(f"行の範囲は 1〜{MAX_LINES} 行で指定してください")
    last = first + count - 1
    if last > len(lines):
        raise KisoError(f"{path.name} は全 {len(lines)} 行です。指定範囲を確認してください")
    selected = lines[first - 1 : last]
    if sum(map(len, selected)) > budget:
        raise KisoError("指定した内容が長すぎます。行の範囲を狭めてください")
    body = "\n".join(f"{n:6}\t{s}" for n, s in enumerate(selected, first))
    if len(body) > min(budget, MAX_OUTPUT):
        raise KisoError("指定した内容が長すぎます。行の範囲を狭めてください")
    return Output(
        body, details={"path": str(path), "lines": len(lines), "first": first, "last": last}
    )
