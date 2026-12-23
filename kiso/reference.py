"""Offline Japanese reference shared by the CLI, sessions and docs generator."""

from __future__ import annotations

from .util import KisoError, dumps

TITLES = {
    "cli": "起動と管理",
    "command": "スラッシュコマンド",
    "skill": "同梱スキル",
    "option": "起動オプション",
    "tool": "組み込みツール",
    "hook": "フックイベント",
}
TOPICS = {
    "cli": "cli",
    "commands": "command",
    "skills": "skill",
    "options": "option",
    "tools": "tool",
    "hooks": "hook",
}


def _entries(lines, registered, kind):
    remaining = set(registered)
    for line in lines.strip().splitlines():
        if not line.strip():
            continue
        usage, _, desc = line.strip().partition("  ")
        key = usage.split()[0]
        if key not in remaining or not desc.strip():
            raise ValueError(f"Unregistered, duplicate or empty {kind} description for {key}")
        remaining.remove(key)
        yield key, usage, desc.strip()
    if remaining:
        raise ValueError(f"Missing {kind} descriptions for {sorted(remaining)}")


def entries():
    """Use real parser spellings, aliases and tool schemas, without loading a project."""
    from . import help_ja as info
    from .catalog import BUILTINS
    from .cli import COMMANDS as CLI
    from .cli import parser
    from .commands import ALIASES, COMMANDS, RECIPES
    from .hooks import EVENTS

    groups = (
        ("cli", info.CLI, CLI),
        ("command", info.SLASH, set(COMMANDS).difference(ALIASES)),
        ("option", info.OPTIONS, {a.dest: a for a in parser()._actions if a.option_strings}),
        ("tool", info.TOOLS, BUILTINS),
        ("hook", info.HOOKS, EVENTS),
    )
    for group, source, registry in groups:
        for key, usage, description in _entries(source, registry, group):
            name, kind, aliases, extra = key, group, [], {}
            if group == "cli":
                usage = "kiso " + usage
            elif group == "command":
                name, usage = "/" + key, "/" + usage
                aliases = ["/" + alias for alias, dest in ALIASES.items() if dest == key]
                if key in RECIPES:
                    kind = "skill"
            elif group == "option":
                action = registry[key]
                name = next(
                    (s for s in action.option_strings if s.startswith("--")),
                    action.option_strings[0],
                )
                aliases = [s for s in action.option_strings if s != name]
                usage = name
                if action.nargs != 0:
                    value = action.metavar or "/".join(map(str, action.choices or [])) or "値"
                    usage += f" [{value}]" if action.nargs == "?" else f" {value}"
            elif group == "tool":
                schema = registry[key].schema
                required = list(schema.get("required", ()))
                extra = {
                    "required": required,
                    "optional": [k for k in schema.get("properties", {}) if k not in required],
                    "input_schema": schema,
                }
            yield dict(
                kind=kind, name=name, usage=usage, description=description, aliases=aliases, **extra
            )


def lookup(query):
    """Exact spelling wins, then a partial match on the name, usage or description."""
    key = " ".join(query.casefold().split())
    items = list(entries())
    if key in ("", "all"):
        return items
    if key in TOPICS:
        return [e for e in items if e["kind"] == TOPICS[key]]
    exact, related = [], []
    for e in items:
        names = [e["name"], *e["aliases"]]
        if e["kind"] == "cli":
            names.append("kiso " + e["name"])
        if key in (s.casefold() for s in names):
            exact.append(e)
        elif key in " ".join([e["usage"], *e["aliases"], e["description"]]).casefold():
            related.append(e)
    if not (exact or related):
        raise KisoError("該当する項目がありません。kiso help all で全項目を確認できます。")
    return exact or related


def render_help(query, *, as_json=False):
    items = lookup(query)
    if as_json:
        return dumps(items, True)
    lines = []
    for kind, title in TITLES.items():
        matches = [item for item in items if item["kind"] == kind]
        if not matches:
            continue
        lines.append("■ " + title)
        for entry in matches:
            title_line = entry["usage"]
            if entry["aliases"]:
                title_line += "  (" + ", ".join(entry["aliases"]) + ")"
            lines.extend([title_line, "  " + entry["description"]])
            if kind == "tool":
                for label, field in (("必須", "required"), ("任意", "optional")):
                    if entry[field]:
                        lines.append("  " + label + "  " + ", ".join(entry[field]))
        lines.append("")
    return "\n".join(lines).rstrip()


def cli_help(args, parser):
    # Preserve option-looking search terms including --help and --output-format.
    query, fmt = [], "text"
    i = 0
    while i < len(args):
        token = args[i]
        i += 1
        if token == "--":
            query.extend(args[i:])
            break
        opt, sep, value = token.partition("=")
        if opt in ("--cwd", "--home", "--output-format") and (
            sep or (i < len(args) and not args[i].startswith("-"))
        ):
            if not sep:
                value = args[i]
                i += 1
            if opt == "--output-format":
                if value not in ("json", "text"):
                    raise KisoError("kiso help は --output-format text または json に対応します。")
                fmt = value
            continue
        query.append(token)
    if not query and fmt == "text":
        parser.print_help()
    else:
        print(render_help(" ".join(query), as_json=fmt == "json"))
    return 0
