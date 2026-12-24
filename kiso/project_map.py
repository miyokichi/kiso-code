"""On-demand, bounded indexes of project files and definitions. No workspace imports."""

from __future__ import annotations

import ast
import re
import unicodedata
import warnings
from collections import defaultdict
from pathlib import Path

from .files import _bytes, _decode
from .references import MAX_LINES, Reference
from .search import SKIP, Search, _ignore, _ignores
from .util import Denied, KisoError, printable_path

FILE_LIMIT = 3000
SYMBOL_LIMIT = 6000
BYTE_LIMIT = 12 * 1024 * 1024
UNIT_LIMIT = 256 * 1024

# Only promise the declaration line for languages without a standard-library parser.
_DECLARATIONS = {
    "js jsx mjs cjs ts tsx mts cts": (
        r"(?:(?:export|default|declare|abstract|async)\s+)*"
        r"(?:(function|class|interface|enum|type|namespace)\s*\*?\s+([\w$]+)"
        r"|(?:const|let|var)\s+([\w$]+)\s*(?::[^=]+)?=\s*(?:async\s*)?"
        r"(?:function\b|(?:\([^)]*\)|[\w$]+)\s*(?::[^=]+)?=>))"
    ),
    "go": r"(func|type)\s+(?:\([^)]*\)\s+)?(\w+)",
    "rs": r"(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?(fn|struct|enum|trait|mod|type)\s+(\w+)",
    "java kt kts cs swift": (
        r"(?:(?:public|private|abstract|static|internal|final|open|data|sealed|partial|protected)\s+)*"
        r"(class|struct|enum|interface|record|protocol|fun|func)\s+(\w+)"
    ),
    "rb": r"(class|module|def)\s+((?:self\.)?[\w:]+[!?=]?)",
    "sh bash zsh": r"(function)\s+([\w-]+)|([\w-]+)\s*\(\s*\)\s*\{",
    "c cc cpp cxx h hpp": r"(struct|enum|namespace|class)\s+(\w+)",
}
_PATTERNS = {
    ext: re.compile(pattern) for group, pattern in _DECLARATIONS.items() for ext in group.split()
}
_PYTHON = {"py", "pyi", "pyw"}
_NODE = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _python_defs(text):
    # Suppress warnings containing the source line. Syntax errors in an unfinished
    # file must not prevent discovery of the rest of the project.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        tree = ast.parse(text)
    queue = [(tree, "")]
    while queue:
        node, prefix = queue.pop()
        if isinstance(node, _NODE):
            kind = "class" if isinstance(node, ast.ClassDef) else "def"
            first = node.decorator_list[0].lineno if node.decorator_list else node.lineno
            name = prefix + node.name
            yield name, kind, first, node.end_lineno, True
            prefix = name + "."
        queue.extend(
            (child, prefix)
            for child in reversed(list(ast.iter_child_nodes(node)))
            if isinstance(child, (ast.stmt, ast.ExceptHandler, ast.match_case))
        )


def _definitions(ext, text):
    if ext in _PYTHON:
        yield from _python_defs(text)
        return
    for n, line in enumerate(text.replace("\r\n", "\n").replace("\r", "\n").split("\n"), 1):
        match = _PATTERNS[ext].match(line[:1024].lstrip())
        if match:
            kind, name, *other = match.groups()
            yield name or other[0], kind or "function", n, n, False


def _permitted(policy):
    if not all(policy.visible(name) for name in ("Read", "Glob")) or not policy.readable(
        policy.cwd
    ):
        raise Denied("コードマップには Read と Glob の権限が必要です")
    if policy.decision("Glob", {"path": str(policy.cwd)}).action != "allow":
        raise Denied("このディレクトリでは Glob を利用できません")
    # A subdirectory opened via --cwd or /cd must not lose exclusions inherited
    # from the repository root. Only read ignore files inside that root.
    rules = []
    if policy.cwd.is_relative_to(policy.root):
        path = policy.root
        for part in policy.cwd.relative_to(path).parts:
            rules.extend(_ignores(policy, path))
            path = path / part
            if part in SKIP or _ignore(path, True, rules):
                raise Denied("このディレクトリはコードマップの検索対象外です")
    return rules


def listed_path(policy, name):
    """Recheck traversal, ignore files and permission rules when opening a preview."""
    rules = _permitted(policy)
    denied = Denied("このファイルはコードマップから開けません")
    if not isinstance(name, str) or not name or len(name) > 512 or not printable_path(name):
        raise denied
    rel = Path(name)
    if (
        rel.is_absolute()
        or ".." in rel.parts
        or not rel.parts
        or policy.resolve(name) != policy.cwd / rel
    ):
        raise denied
    path = policy.cwd
    search = Search(policy)
    for part in rel.parts:
        rules.extend(_ignores(policy, path))
        path = path / part
        if (
            part in SKIP
            or path.is_symlink()
            or _ignore(path, path.is_dir(), rules)
            or not search._ok(path, "Glob")
            or not policy.readable(path)
        ):
            raise denied
    if not path.is_file():
        raise denied
    return path


def _item(path, name="", kind="file", first=None, last=None, exact=False):
    # Large classes remain findable. Mark the one-line anchor explicitly instead
    # of silently truncating their bodies or creating an unusable reference.
    end = last if not first or last - first < MAX_LINES else first
    return {
        "path": path,
        "name": name,
        "kind": kind,
        "first": first,
        "last": end,
        "exact": exact and end == last,
        "reference": Reference(path, first, end).token,
    }


def _overview(files, symbols):
    """Give a first screen of entry points and a few public definitions per file."""
    groups = defaultdict(list)
    for row in symbols:
        groups[row["path"]].append(row)

    def order(row):
        path = Path(row["path"])
        auxiliary = bool(
            {"tests", "test", "examples", "docs", "vendor", "build", "dist"}.intersection(
                path.parts
            )
        )
        entry_point = path.stem in {
            "main",
            "__main__",
            "cli",
            "app",
            "index",
            "server",
            "lib",
            "mod",
        }
        return (row["path"] not in groups, auxiliary, not entry_point, len(path.parts), row["path"])

    tail = []
    for row in sorted(files, key=order):
        yield row
        definitions = groups.get(row["path"], ())
        ordered = sorted(
            definitions,
            key=lambda d: (
                d["name"].rsplit(".", 1)[-1].startswith("_"),
                "." in d["name"],
                d["first"],
            ),
        )
        yield from ordered[:2]
        tail.extend(ordered[2:])
    yield from tail


def index(policy):
    rules = _permitted(policy)
    search = Search(policy)
    files = []
    symbols = []
    remaining = BYTE_LIMIT
    limited = False
    for path in search.walk(policy.cwd, "Glob", "**/*", inherited=rules):
        if len(files) >= FILE_LIMIT:
            limited = True
            break
        name = path.relative_to(policy.cwd).as_posix()
        if len(name) > 512 or not printable_path(name) or '"' in name or name.startswith("~"):
            continue
        if not policy.readable(path) or policy.resolve(path) != path:
            continue
        files.append(_item(name))
        ext = path.suffix.lower().lstrip(".")
        if ext not in _PYTHON and ext not in _PATTERNS:
            continue
        try:
            if len(symbols) >= SYMBOL_LIMIT or path.stat().st_size > min(UNIT_LIMIT, remaining):
                limited = True
                continue
            raw = _bytes(path, min(UNIT_LIMIT, remaining))
            remaining -= len(raw)
            for identifier, kind, first, last, exact in _definitions(ext, _decode(raw)):
                if len(symbols) >= SYMBOL_LIMIT:
                    limited = True
                    break
                if len(identifier) <= 200 and identifier.isprintable():
                    symbols.append(_item(name, identifier, kind, first, last, exact))
        except (KisoError, OSError, ValueError, SyntaxError, RecursionError, OverflowError):
            continue
    return {
        "files": len(files),
        "symbols": len(symbols),
        "limited": limited,
        "items": list(_overview(files, symbols)),
    }


def _fold(value):
    return unicodedata.normalize("NFKC", value).casefold()


def find(catalog, query="", limit=60):
    if (
        not isinstance(query, str)
        or type(limit) is not int
        or not 1 <= limit <= FILE_LIMIT + SYMBOL_LIMIT
    ):
        raise KisoError("Expected a text query and a positive result limit")
    words = _fold(query).split()
    if len(words) > 24 or len(query) > 512:
        raise KisoError("検索語を短くしてください")
    if not words:
        return {**catalog, "matches": len(catalog["items"]), "items": catalog["items"][:limit]}
    matches = []
    for row in catalog["items"]:
        name, path = _fold(row["name"]), _fold(row["path"])
        if not all(word in name or word in path for word in words):
            continue
        key = name.rsplit(".", 1)[-1] or path.rsplit("/", 1)[-1]
        rank = min(
            0
            if word in (key, name, path)
            else 1
            if key.startswith(word)
            else 2
            if word in name
            else 3
            if word in key
            else 4
            for word in words
        )
        matches.append(((rank, path, row["first"] or 0, name), row))
    matches.sort(key=lambda pair: pair[0])
    return {**catalog, "matches": len(matches), "items": [row for _, row in matches[:limit]]}


def format_map(report):
    rows = [f"{report['files']} ファイル · {report['symbols']} 定義 · {report['matches']} 件一致"]
    for row in report["items"]:
        label = ""
        if row["name"]:
            note = "" if row["exact"] else "  (宣言行)"
            label = f"  {row['kind']} {row['name']}{note}"
        rows.append(f"{row['reference']}{label}")
    if len(report["items"]) < report["matches"]:
        rows.append("一部を表示しています。/map 名前 で絞り込めます。")
    if report["limited"]:
        rows.append("サイズまたは件数の上限に達したため、一部の定義・ファイルを省略しました。")
    return "\n".join(rows)
