"""Hierarchical context, scoped rules and project-local durable notes."""

from __future__ import annotations

import re
from pathlib import Path

from .files import _bytes
from .markdown import frontmatter
from .permissions import match_path, secret_file
from .search import expand
from .util import KisoError, atomic_write, clip, digest, safe_name, secure_dir


def ancestors(root, folder):
    if folder.is_relative_to(root):
        yield root
        for name in folder.relative_to(root).parts:
            root = root / name
            yield root


def paths_match(paths, rel):
    return any(
        match_path(pattern.removeprefix("./"), rel)
        for group in ([paths] if isinstance(paths, str) else paths)
        for raw in re.split(r",(?![^{]*\})", group)
        for pattern in expand(raw.strip())
    )


class Memory:
    def __init__(self, config, policy, *, scope="", persist=True):
        self.config, self.policy = config, policy
        project = digest(str(config.root).encode())[:20]
        self.location = config.home / "projects" / project / "memory"
        if scope:
            self.location = self.location / "agents" / safe_name(scope.replace(":", "-"))
        self.persist = persist
        self.enabled = bool(config.data.get("autoMemoryEnabled", True)) and not (
            config.bare or config.safe
        )
        self.loaded = {}
        self.warnings = []
        self.notify = lambda path, reason: None

    @property
    def user_dirs(self):
        dirs = [self.config.home]
        if self.config.data.get("importClaudeUserSettings"):
            dirs.insert(0, Path.home() / ".claude")
        return dirs

    def _allowed(self, path, *, personal=False):
        if not path.is_file() or secret_file(path) or path.resolve() == self.policy.credential_path:
            return False
        root = self.policy.root
        relative = path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)
        if any(
            match_path(pattern, relative) or match_path(pattern, str(path))
            for pattern in self.config.data.get("claudeMdExcludes", [])
        ):
            return False
        if personal and any(
            path.is_relative_to(d) and path.resolve().is_relative_to(d.resolve())
            for d in self.user_dirs
        ):
            return True
        try:
            return (
                self.policy.decision("Read", {"file_path": str(path)}, internal=True).action
                == "allow"
            )
        except KisoError:
            return False

    def _load(self, p, seen, depth=0, *, personal=False):
        if (
            depth > 5
            or len(seen) >= 120
            or not self._allowed(p, personal=personal)
            or p.resolve() in seen
        ):
            return ""
        seen.add(p.resolve())
        try:
            raw = _bytes(p, limit=200_000).decode("utf-8-sig")
        except (OSError, UnicodeError, KisoError) as e:
            self.warnings.append(str(e))
            return ""

        def include(m):
            other = p.parent / m[1]
            return (
                self._load(other, seen, depth + 1, personal=personal)
                if self._allowed(other, personal=personal)
                else m[0]
            )

        body = re.sub(r"(?m)^[ \t]*@([^\s`]+)[ \t]*$", include, raw)
        return clip(body, 32000)

    def _collect(self, folder, target=None):
        out = {}
        if self.config.bare or self.config.safe:
            return out
        plugins = self.config.data.get("pluginConfigs", {})
        builtin = plugins.get("cc-plugin-agents-md@builtin", plugins.get("agents-md@builtin", {}))
        choices = builtin.get("options", {}).get(
            "instructionFiles", self.config.data.get("instructionFiles", "claude-md-or-agents-md")
        )
        if choices == "managed-only":
            return out
        root = next((r for r in self.policy.roots if folder.is_relative_to(r)), None)
        if not root:
            return out
        entries = [(d, True) for d in self.user_dirs] + [
            (p, False) for p in ancestors(root, folder)
        ]
        has_claude = any(
            (d / f).is_file()
            for d, personal in entries
            if not personal
            for f in ("CLAUDE.md", ".claude/CLAUDE.md", "CLAUDE.local.md")
        )
        include_agents = choices == "claude-md-and-agents-md" or (
            choices == "claude-md-or-agents-md" and not has_claude
        )
        seen = set()
        for parent, user in entries:
            paths = [parent / "CLAUDE.md", parent / "CLAUDE.local.md"]
            if user:
                paths.append(parent / "KISO.md")
                dirs = [parent]
            else:
                dirs = [parent / ".claude", parent / ".kiso"]
                paths.extend([parent / ".claude/CLAUDE.md", parent / ".kiso/KISO.md"])
                if include_agents:
                    paths.extend([parent / "AGENTS.md", parent / ".claude/AGENTS.md"])
            for p in paths:
                if p in self.loaded:
                    continue
                text = self._load(p, seen, personal=user)
                if text:
                    out[p] = text
            for d in dirs:
                rules = d / "rules"
                if not rules.is_dir() or rules.is_symlink():
                    continue
                for p in sorted(rules.rglob("*.md"))[:200]:
                    if p in self.loaded:
                        continue
                    body = self._load(p, seen, personal=user)
                    if not body:
                        continue
                    try:
                        meta, body = frontmatter(body)
                        if meta.get("paths") and (
                            not target
                            or not paths_match(
                                meta["paths"],
                                target.relative_to(root if user else parent).as_posix(),
                            )
                        ):
                            continue
                    except (KisoError, ValueError) as e:
                        self.warnings.append(f"{p}: {e}")
                        continue
                    out[p] = body
        for p, text in out.items():
            self.loaded[p] = text
            self.notify(p, "file" if target else "session_start")
        return out

    def on_file(self, p):
        path = Path(p).resolve()
        entries = self._collect(path.parent, path)
        return clip(
            "\n\n".join(f"Instructions from {p}:\n{text}" for p, text in entries.items()), 20000
        )

    def start(self):
        self._collect(self.policy.cwd)
        return self.context()

    def context(self):
        result = [f"Instructions from {p}:\n{text}" for p, text in self.loaded.items()]
        if self.enabled:
            text = self.read()
            if text:
                result.append("Long-term project notes (verify against current code):\n" + text)
        return clip("\n\n".join(result), 65000)

    def read(self, name="MEMORY.md"):
        if not self.enabled or not self.persist:
            return ""
        path = self.location / safe_name(name)
        if not path.is_file() or path.is_symlink():
            return ""
        lines = _bytes(path, limit=200_000).decode().splitlines()
        if len(lines) > 200 or path.stat().st_size > 25000:
            msg = "Project memory truncated to 200 lines or 25 KB"
            if msg not in self.warnings:
                self.warnings.append(msg)
        return "\n".join(lines[:200]).encode()[:25000].decode(errors="ignore")

    def write(self, content, *, name="MEMORY.md", append=True):
        if not self.enabled or not self.persist:
            raise KisoError("Persistent memory is disabled")
        if not name.endswith(".md"):
            raise KisoError("Memory files must use .md")
        path = secure_dir(self.location) / safe_name(name)
        before = (
            _bytes(path, limit=200_000).decode()
            if append and path.exists() and not path.is_symlink()
            else ""
        )
        text = (before.rstrip() + "\n" if before else "") + content.strip() + "\n"
        if len(text.encode()) > 200_000:
            raise KisoError("Memory file too large")
        atomic_write(path, text.encode(), mode=0o600)
        return str(path)
