"""Stage portable instructions as a local plugin without activating it."""

from __future__ import annotations

import argparse
import re
import shlex
import tempfile
import tomllib
from pathlib import Path

from .config import Config, validate_endpoint
from .files import _bytes
from .markdown import frontmatter
from .util import KisoError, clip, dumps, load_json, safe_name, secure_dir, terminal, uid

SOURCES = ("codex", "gemini", "cursor", "claude")
GUIDANCE = {
    "codex": "AGENTS.md",
    "gemini": "GEMINI.md",
    "cursor": ".cursorrules",
    "claude": "CLAUDE.md",
}


def options(parser):
    parser.add_argument("product", nargs="?", choices=SOURCES)
    parser.add_argument("--source", type=Path, help="Parent of the tool's configuration directory")
    parser.add_argument(
        "--include-mcp", action="store_true", help="Stage sanitized MCP definitions, disabled"
    )
    parser.add_argument("--scope", choices=["project", "user"], default="project")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--yes", action="store_true", help="Create the review copy. Never activates the plugin."
    )
    group.add_argument("--dry-run", action="store_true")
    return parser


def _mcp(spec):
    """Avoid copying credential values and shell environment overrides."""
    result = {"disabled": True}
    if address := spec.get("httpUrl") or spec.get("url"):
        validate_endpoint(address)
        result.update(url=address, type="sse" if spec.get("type") == "sse" else "http")
    elif spec.get("command"):
        argv = [spec["command"], *spec.get("args", [])]
        if not all(isinstance(v, str) for v in argv) or any(
            re.search(r"(?i)(password|token|authorization|secret|api[_-]?key|sk-[a-z0-9]{12,})", v)
            for v in argv
        ):
            raise KisoError("Command contains potential credentials")
        result.update(command=argv[0], args=argv[1:], type="stdio")
    else:
        raise KisoError("Not a portable MCP configuration")
    if (token := spec.get("bearer_token_env_var")) and re.fullmatch(r"[A-Za-z_]\w*", token):
        result["headers"] = {"Authorization": "Bearer $" + "{" + token + "}"}
    return result


def stage(config, opts):
    if config.safe or config.restricted:
        raise KisoError("Import is disabled in safe and restricted modes")
    base = (
        opts.source.expanduser()
        if opts.source
        else Path.home()
        if opts.scope == "user"
        else config.root
    )
    base = (config.cwd / base).resolve(strict=True)
    if not base.is_dir():
        raise KisoError("Choose the directory containing .codex, .gemini, .cursor or .claude")
    target = config.home / "imports"
    name = "import-" + (opts.product or "all") + "-" + uid()[:8]
    files = {}
    ignored = []
    servers = {}
    total = 0

    def valid(path):
        if not path.is_file():
            return False
        if path.resolve() != path or not path.is_relative_to(base):
            ignored.append(f"Skipped linked file {path}")
            return False
        return True

    def add(key, data):
        nonlocal total
        if key in files:
            ignored.append("Duplicate destination " + key)
            return
        raw = data.encode()
        total += len(raw)
        if total > 8_000_000 or len(files) >= 500:
            raise KisoError("Import too large. Select a single source.")
        files[key] = raw

    def document(product, path, part, slug):
        if not valid(path):
            return
        try:
            raw = _bytes(path, limit=180000).decode("utf-8-sig")
            if path.suffix == ".toml":
                meta = tomllib.loads(raw)
                body = meta.get("developer_instructions") or meta.get("prompt") or ""
            else:
                meta, body = frontmatter(raw)
            if not isinstance(body, str) or not body.strip():
                raise KisoError("No portable prompt")
            label = product + "-" + re.sub(r"[^\w.-]", "-", slug).strip("-")[:65]
            desc = clip(str(meta.get("description") or f"Imported {product} {slug}"), 400)
            # A migrated instruction is text, not a new command or permission grant.
            body = (
                body.replace("!`", "! `").replace("```!", "``` !").replace("{{args}}", "$ARGUMENTS")
            )
            header = {"name": label, "description": desc}
            if part == "agents":
                header["tools"] = "Read,Glob,Grep"
            else:
                header["disable-model-invocation"] = True
            rel = f"skills/{label}/SKILL.md" if part == "skills" else f"{part}/{label}.md"
            add(rel, "---\n" + dumps(header) + "\n---\n" + body.strip() + "\n")
        except (KisoError, ValueError, UnicodeError, OSError) as exc:
            ignored.append(f"{path.relative_to(base)} ({type(exc).__name__})")

    for product in (opts.product,) if opts.product else SOURCES:
        folder = base / ("." + product)
        if folder.is_symlink():
            ignored.append("Skipped linked directory " + folder.name)
            continue
        guidance = base / GUIDANCE[product]
        document(product, guidance, "commands", "instructions")
        if folder / GUIDANCE[product] != guidance:
            document(product, folder / GUIDANCE[product], "commands", "user-instructions")
        paths = [
            (folder / "commands", "commands"),
            (folder / "agents", "agents"),
            (folder / "rules", "commands"),
            (folder / "skills", "skills"),
        ]
        if product == "codex":
            paths.append((base / ".agents/skills", "skills"))
        for directory, part in paths:
            if not directory.is_dir() or directory.resolve() != directory:
                continue
            for p in sorted(directory.rglob("SKILL.md" if part == "skills" else "*"))[:1200]:
                if p.suffix.lower() not in {".md", ".mdc", ".toml"}:
                    continue
                slug = (
                    p.parent.name
                    if part == "skills"
                    else "-".join(p.relative_to(directory).with_suffix("").parts)
                )
                if directory.name == "rules":
                    slug = "rule-" + slug
                document(product, p, part, slug)
        if not opts.include_mcp:
            continue
        settings = {
            "codex": [folder / "config.toml"],
            "gemini": [folder / "settings.json"],
            "cursor": [folder / "mcp.json"],
            "claude": [base / ".mcp.json", folder / "settings.json"],
        }
        for p in settings[product]:
            if not valid(p):
                continue
            try:
                data = (
                    tomllib.loads(_bytes(p, limit=1_000_000).decode("utf-8-sig"))
                    if p.suffix == ".toml"
                    else load_json(p, limit=1_000_000)
                )
                for key, spec in data.get("mcp_servers", data.get("mcpServers", {})).items():
                    try:
                        servers[safe_name(product + "-" + key)] = _mcp(spec)
                    except (TypeError, ValueError, AttributeError, KisoError):
                        ignored.append(f"Skipped MCP server {key}")
            except (TypeError, ValueError, AttributeError, KisoError, OSError):
                ignored.append(f"Skipped invalid settings {p.relative_to(base)}")
    if servers:
        add(".mcp.json", dumps({"mcpServers": servers}, True) + "\n")
    result = {
        "source": str(base),
        "files": sorted(files),
        "skipped": ignored,
        "disabled_servers": list(servers),
        "applied": False,
        "active": False,
    }
    if files and opts.yes:
        add(
            ".claude-plugin/plugin.json",
            dumps(
                {
                    "name": name,
                    "version": "0.1.0",
                    "description": "Review copy from " + (opts.product or "coding tools"),
                },
                True,
            )
            + "\n",
        )
        if target.is_symlink():
            raise KisoError("Imports directory must not be a symlink")
        secure_dir(target)
        with tempfile.TemporaryDirectory(dir=target) as tmp:
            draft = Path(tmp) / "draft"
            for rel, raw in files.items():
                path = draft / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as fp:
                    fp.write(raw)
                path.chmod(0o600)
            path = target / name
            if path.exists() or path.is_symlink():
                raise KisoError("Import destination already exists")
            draft.rename(path)
        result.update(
            applied=True,
            plugin_dir=str(path),
            activation="Review the files before using --plugin-dir",
        )
    return result


def slash(config, raw):
    p = options(
        argparse.ArgumentParser(
            prog="/import", allow_abbrev=False, add_help=False, exit_on_error=False
        )
    )
    try:
        args, unknown = p.parse_known_args(shlex.split(raw))
        if unknown:
            raise KisoError("Unknown import options. Use " + p.format_usage().strip())
        return stage(config, args)
    except argparse.ArgumentError as exc:
        raise KisoError(str(exc)) from exc


def main(argv):
    p = options(
        argparse.ArgumentParser(prog="kiso import", description=__doc__, allow_abbrev=False)
    )
    p.add_argument("--cwd", type=Path)
    p.add_argument("--home", type=Path)
    ns = p.parse_args(argv)
    c = Config.load(ns.cwd, home=ns.home, bare=True)
    print(terminal(dumps(stage(c, ns), True)))
    return 0
