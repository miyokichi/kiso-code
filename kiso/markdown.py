"""A bounded subset of front matter. No constructors, tags or object loading."""

from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path

from .util import KisoError, clip, split_list


def _scalar(s):
    s = s.strip()
    if s.startswith("[") and s.endswith("]") and len(s) > 2:
        try:
            return json.loads(s)
        except ValueError:
            return [_scalar(x) for x in re.split(r",(?![^()]*\))", s[1:-1])]
    if s.startswith("'") and s.endswith("'"):
        return s[1:-1].replace("''", "'")
    if (
        s.startswith(('"', "{", "["))
        or s in {"true", "false", "null"}
        or re.fullmatch(r"-?\d+(\.\d+)?", s)
    ):
        try:
            return json.loads(s)
        except ValueError:
            pass
    return re.sub(r"\s+#.*$", "", s)


def frontmatter(raw: str):
    raw = raw.removeprefix("\ufeff").replace("\r\n", "\n")
    parts = re.match(r"\A---[ \t]*\n(.*?)^---[ \t]*(?:\n|$)", raw, flags=re.MULTILINE | re.DOTALL)
    if not parts:
        return {}, raw
    source = parts[1]
    if source.strip().startswith("{"):
        return json.loads(source), raw[parts.end() :]
    lines = []
    for line in source.splitlines():
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        level = len(line) - len(line.lstrip())
        if text.startswith("- ") and re.match(r"^-[ ]+[\w.-]+:(?:\s|$)", text):
            lines.extend([(level, "-"), (level + 2, text[2:].strip())])
        else:
            lines.append((level, text))

    def parse(i, level, depth):
        if depth > 16:
            raise KisoError("Front matter too deeply nested")
        seq = lines[i][1] == "-" or lines[i][1].startswith("- ")
        obj = [] if seq else {}
        while i < len(lines) and lines[i][0] == level:
            text = lines[i][1]
            if seq:
                if not (text == "-" or text.startswith("- ")):
                    break
                value = text[1:].strip()
            else:
                key, sep, value = text.partition(":")
                if not sep:
                    raise KisoError(f"Invalid front matter line {text[:80]!r}")
                value = value.strip()
            i += 1
            if value in (">", ">-", "|", "|-", ">+", "|+"):
                j = i
                while i < len(lines) and lines[i][0] > level:
                    i += 1
                val = (" " if value[0] == ">" else "\n").join(t for _, t in lines[j:i])
            elif not value and i < len(lines) and lines[i][0] > level:
                val, i = parse(i, lines[i][0], depth + 1)
            else:
                val = _scalar(value)
            if seq:
                obj.append(val)
            else:
                obj[str(_scalar(key))] = val
        return obj, i

    result, n = parse(0, lines[0][0], 0) if lines else ({}, 0)
    if n != len(lines) or not isinstance(result, dict):
        raise KisoError("Unsupported front matter. Use an indented mapping or JSON.")
    return result, raw[parts.end() :]


@dataclass
class Document:
    name: str
    body: str
    meta: dict = field(default_factory=dict)
    path: Path | None = None
    trusted: bool = False
    plugin: Path | None = None

    @property
    def description(self):
        fallback = next((s.strip("# ") for s in self.body.splitlines() if s.strip()), self.name)
        return clip(
            str(self.meta.get("description", fallback))
            + " "
            + str(self.meta.get("when_to_use", "")),
            480,
        ).strip()

    def expand(self, args, *, root, home, session_id, effort=None, shell=None):
        try:
            words = shlex.split(args)
        except ValueError:
            words = args.split()
        names = split_list(self.meta.get("arguments", []))
        vars_ = {
            "CLAUDE_PROJECT_DIR": str(root),
            "CLAUDE_SKILL_DIR": str(self.path.parent if self.path else root),
            "CLAUDE_SESSION_ID": session_id,
            "CLAUDE_EFFORT": effort or "auto",
        }
        if self.plugin:
            vars_.update(
                CLAUDE_PLUGIN_ROOT=str(self.plugin),
                CLAUDE_PLUGIN_DATA=str(home / "plugin-data" / self.name.split(":")[0]),
            )
        used = False

        def replace(match):
            nonlocal used
            token = match[0][1:]
            if token.startswith("{"):
                return vars_.get(token[1:-1], match[0])
            if token == "ARGUMENTS":
                used = True
                return args
            if token in names:
                i = names.index(token)
            elif token.isdigit():
                i = int(token)
            elif token.startswith("ARGUMENTS["):
                i = int(token[10:-1])
            else:
                return match[0]
            used = True
            return words[i] if i < len(words) else ""

        def sub(body):
            return re.sub(r"\$(?:\{[\w_]+\}|ARGUMENTS\[\d+\]|\d+|[\w_]+)", replace, body)

        # Parse command markers before inserting arguments to prevent arguments
        # from creating new executable sections.
        pos, parts = 0, []
        for m in re.finditer(
            r"!`([^`\n]+)`|^```![ \t]*\n(.*?)^```[ \t]*$", self.body, re.MULTILINE | re.DOTALL
        ):
            parts.append(sub(self.body[pos : m.start()]))
            if not shell:
                raise KisoError("Embedded shell command needs Bash approval")
            parts.append(shell(sub(m[1] or m[2]).strip(), self.meta.get("shell", "bash")))
            pos = m.end()
        parts.append(sub(self.body[pos:]))
        if args and not used:
            parts.append("\nARGUMENTS: " + args)
        return "".join(parts).strip()
