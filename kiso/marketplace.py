"""Local manifest marketplaces. Register paths, never run package install scripts."""

from __future__ import annotations

from pathlib import Path

from .util import KisoError, atomic_write, dumps, load_json, safe_name


def catalog(folder):
    root = Path(folder).resolve()
    file = root / ".claude-plugin/marketplace.json"
    if not file.exists():
        file = root / "marketplace.json"
    if file.is_symlink():
        raise KisoError("Marketplace manifest may not be a symlink")
    data = load_json(file)
    name = safe_name(data["name"], "marketplace name")
    items = {}
    for plug in data["plugins"]:
        key = safe_name(plug["name"], "plugin name")
        if key in items:
            raise KisoError("Duplicate marketplace entry: " + key)
        source = plug.get("source")
        path = None
        if isinstance(source, str):
            candidate = (root / source).resolve()
            if (
                not candidate.is_relative_to(root)
                or candidate == root
                or Path(source).is_absolute()
            ):
                raise KisoError("Plugin entry must be a relative path within the marketplace")
            path = str(candidate)
        items[key] = {
            "path": path,
            "description": str(plug.get("description", "")),
            "version": plug.get("version", "local"),
        }
    return name, items


def lookup(settings, value, cwd):
    if "@" not in value or (cwd / value).exists():
        return (cwd / Path(value).expanduser()).resolve()
    plugin, name = value.rsplit("@", 1)
    root = settings.get("marketplaces", {}).get(name)
    if not root:
        raise KisoError("Unknown local marketplace: " + name)
    owner, entries = catalog(root)
    if owner != name or plugin not in entries:
        raise KisoError("Marketplace name changed or missing plugin")
    item = entries[plugin]
    if not item["path"]:
        raise KisoError("Only local directory and ZIP entries are supported")
    return Path(item["path"])


def manage(settings, cwd, values):
    data = settings.setdefault("marketplaces", {})
    action = values[0] if values else "list"
    if action == "add" and len(values) == 2:
        folder = (cwd / Path(values[1]).expanduser()).resolve()
        name, items = catalog(folder)
        if name in data and data[name] != str(folder):
            raise KisoError("Marketplace name already registered")
        data[name] = str(folder)
        return True, {name: list(items)}
    if action == "remove" and len(values) == 2:
        if not data.pop(values[1], None):
            raise KisoError("Unknown marketplace")
        return True, data
    if action in {"list", "update", "search"}:
        matched = {}
        query = " ".join(values[1:]).lower() if action == "search" else ""
        for name, root in data.items():
            key, entries = catalog(root)
            if key != name:
                raise KisoError("Marketplace name changed")
            for plugin, entry in entries.items():
                if not query or query in (plugin + " " + entry["description"]).lower():
                    matched[plugin + "@" + name] = entry
        return False, matched
    raise KisoError("Use plugin marketplace add PATH | list | search QUERY | remove NAME | update")


def init(folder):
    if folder.exists() and any(folder.iterdir()):
        raise KisoError("Choose a new or empty directory")
    name = safe_name(folder.name, "plugin name")
    manifest = {"name": name, "description": "Local project skills", "version": "0.1.0"}
    atomic_write(folder / ".claude-plugin/plugin.json", (dumps(manifest, True) + "\n").encode())
    atomic_write(
        folder / "skills/overview/SKILL.md",
        b"""---
description: Summarize a package and its public interface.
disallowed-tools: Write, Edit, Bash
---
Inspect $ARGUMENTS. Summarize its public interface and list relevant files.
""",
    )
    return str(folder)
