"""Portable glob and regex search. The regex runs in a time-limited child."""

from __future__ import annotations

import itertools
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from .files import _bytes, _decode
from .permissions import match_path
from .types import Output
from .util import KisoError, clip, dumps

SKIP = {
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    "node_modules",
    ".venv",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".cache",
}
TYPES = {
    "py": "py pyi",
    "js": "js jsx cjs mjs",
    "ts": "ts tsx mts cts",
    "rust": "rs",
    "go": "go",
    "java": "java",
    "ruby": "rb",
    "cpp": "cpp cxx c h hpp cc",
    "c": "c h",
    "md": "md mdx markdown",
    "sh": "sh bash zsh",
    "yaml": "yml yaml",
    "json": "json jsonl",
}


def expand(pattern):
    """Expand short brace lists in globs without invoking a shell."""
    if len(pattern) > 4096 or pattern.count("{") > 32:
        raise KisoError("Glob too long or too deeply nested")
    remaining = [pattern]
    count = 0
    emitted = set()
    while remaining:
        current = remaining.pop()
        found = re.search(r"\{([^{}]+)\}", current)
        if found:
            values = found[1].split(",")
            if len(values) + len(remaining) + count > 100:
                raise KisoError("Too many glob alternatives")
            remaining.extend(
                current[: found.start()] + v + current[found.end() :] for v in reversed(values)
            )
        else:
            count += 1
            if current not in emitted:
                emitted.add(current)
                yield current


def _ignores(policy, directory):
    result = []
    for name in (".gitignore", ".ignore", ".kisoignore"):
        path = directory / name
        if not path.is_file() or not policy.readable(path, internal=True):
            continue
        try:
            for line in _bytes(path, limit=262144).decode(errors="replace").splitlines():
                line = line.strip()
                if not line or line[0] == "#":
                    continue
                include = line.startswith("!")
                pattern = line.removeprefix("!")
                folder = pattern.endswith("/")
                pattern = pattern.rstrip("/")
                if "/" not in pattern:
                    pattern = "**/" + pattern
                result.append((directory, pattern.lstrip("/"), include, folder))
        except (OSError, KisoError):
            pass
    return result


def _ignore(path, is_dir, rules):
    ignored = False
    for root, pattern, include, folder in rules:
        if (not folder or is_dir) and match_path(pattern, path.relative_to(root).as_posix()):
            ignored = not include
    return ignored


# Only the bounded file contents selected by the parent cross this boundary.
# A pathological regex cannot pin the agent's interpreter or its other threads.
_WORKER = r"""
import json, re, sys
args, files = json.load(sys.stdin)
flags = re.M
if args.get("-i") or args.get("ignore_case"):
    flags |= re.I
multi = args.get("multiline")
if multi:
    flags |= re.S
try:
    pattern = re.compile(args["pattern"],flags)
except re.error as e:
    print(json.dumps({"error":str(e)}))
    exit_code = 0
    sys.exit(exit_code)
mode = args.get("output_mode","files_with_matches")
total = args.get("head_limit",250) or 2000
skip = args.get("offset",0)
n = args.get("-C",args.get("context",0))
before, after = args.get("-B",n), args.get("-A",n)
result = []
for path,text in files:
    if not pattern.search(text):
        continue
    if mode=="files_with_matches":
        result.append(path)
    elif mode=="count":
        result.append(f"{path}:{sum(1 for _ in pattern.finditer(text))}")
    else:
        lines = text.splitlines()
        matches = set()
        if multi:
            pos, number = 0,0
            for m in pattern.finditer(text):
                number += text.count("\n",pos,m.start())
                pos=m.start()
                matches.update(range(number,number+1+text.count("\n",pos,m.end())))
                if len(matches)>total+skip:
                    break
        else:
            for i,line in enumerate(lines):
                if pattern.search(line):
                    matches.add(i)
                    if len(matches)>total+skip:
                        break
        prev = -1
        for i in sorted(matches):
            for j in range(max(prev+1,0,i-before), min(len(lines),i+after+1)):
                sep = ":" if j in matches else "-"
                number = str(j+1)+sep if args.get("-n",True) else ""
                result.append(path+sep+number+lines[j][:2000])
                prev=j
                if len(result)>total+skip:
                    break
            if len(result)>total+skip:
                break
    if len(result)>total+skip:
        break
print(json.dumps({"lines":result[skip:skip+total], "more":len(result)>total+skip}))
"""


class Search:
    def __init__(self, policy):
        self.policy = policy

    def _ok(self, file, name):
        try:
            return (
                not file.is_symlink()
                and self.policy.decision("Read", {"file_path": str(file)}, internal=True).action
                == "allow"
                and self.policy.decision(name, {"path": str(file)}).action == "allow"
            )
        except (KisoError, OSError):
            return False

    def walk(self, base, name, glob, typ=None, *, inherited=()):
        if not base.exists():
            raise KisoError(f"Search path missing: {base}")
        patterns = list(itertools.islice(expand(glob.removeprefix("./")), 101))
        if len(patterns) > 100:
            raise KisoError("Too many glob alternatives")
        suffixes = set(TYPES.get(typ, typ).split()) if typ else None
        stack = [(base, list(inherited))]
        if base.is_file():
            if self._ok(base, name):
                yield base
            return
        visited = 0
        while stack:
            directory, inherited = stack.pop()
            rules = inherited + _ignores(self.policy, directory)
            try:
                entries = sorted(directory.iterdir(), key=lambda p: p.name)
            except OSError:
                continue
            for p in entries:
                visited += 1
                if visited > 150000:
                    raise KisoError(
                        "Search traversed more than 150,000 paths. Narrow the path or glob."
                    )
                if p.name in SKIP or p.is_symlink() or p == self.policy.home:
                    continue
                is_dir = p.is_dir()
                if _ignore(p, is_dir, rules):
                    continue
                if is_dir:
                    if self._ok(p, name):
                        stack.append((p, rules))
                    continue
                if not p.is_file() or (suffixes and p.suffix[1:] not in suffixes):
                    continue
                rel = p.relative_to(base).as_posix()
                if any(match_path(g, rel) for g in patterns) and self._ok(p, name):
                    yield p

    def display(self, p):
        return os.path.relpath(p, self.policy.cwd)

    def glob(self, args):
        pattern = args["pattern"]
        if os.path.isabs(pattern):
            head = re.split(r"[*?\[{]", pattern, 1)[0]
            directory = Path(head) if head.endswith(os.sep) else Path(head).parent
            base = self.policy.resolve(directory)
            pattern = str(Path(pattern).relative_to(directory))
        else:
            base = self.policy.resolve(args.get("path", "."))
        limit = args.get("limit", 100)
        paths = list(self.walk(base, "Glob", pattern))
        paths.sort(key=lambda x: (-x.stat().st_mtime_ns, str(x)))
        result = "\n".join(self.display(p) for p in paths[:limit])
        if len(paths) > limit:
            result += f"\n[{len(paths) - limit} additional matches. Narrow the pattern.]"
        return Output(clip(result) or "No files found.", details={"count": len(paths)})

    def grep(self, args):
        base = self.policy.resolve(args.get("path", "."))
        pattern = args.get("glob", "**/*")
        if "/" not in pattern:
            pattern = "**/" + pattern
        files, size, skipped = [], 0, 0
        for p in self.walk(base, "Grep", pattern, args.get("type")):
            try:
                raw = _bytes(p, limit=2_000_000)
                if b"\x00" in raw[:4096] and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
                    continue
                text = _decode(raw).replace("\r\n", "\n")
            except (OSError, UnicodeError, KisoError):
                skipped += 1
                continue
            size += len(raw)
            if size > 32_000_000 or len(files) >= 20000:
                skipped += 1
                break
            files.append([self.display(p), text])
        try:
            run = subprocess.run(
                [sys.executable, "-I", "-S", "-c", _WORKER],
                check=False,
                input=dumps([args, files]).encode(),
                timeout=8,
                capture_output=True,
            )
        except subprocess.TimeoutExpired as e:
            raise KisoError("Grep timeout. Simplify the regex or reduce the search scope.") from e
        if run.returncode:
            raise KisoError(clip(run.stderr.decode(errors="replace"), 500))
        obj = json.loads(run.stdout)
        if obj.get("error"):
            raise KisoError("Bad regular expression: " + obj["error"])
        text = "\n".join(obj["lines"]) or "No matches."
        if obj["more"]:
            text += "\n[More matches. Set offset and head_limit.]"
        if skipped:
            text += "\n[Some files skipped due to size, encoding or scan limits.]"
        return Output(clip(text), details={"count": len(obj["lines"]), "truncated": obj["more"]})
