"""Bounded file/config change detection at predictable, synchronous safe points."""

from __future__ import annotations

from pathlib import Path


def _state(path):
    try:
        info = path.lstat()
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    except OSError:
        return None


class Watch:
    """Poll only declared files. Never execute user callbacks inside a signal handler."""

    def __init__(self, agent):
        self.agent = agent
        self.files = {}
        self.settings = {}
        self.dirty = False
        self.initialized = False

    def _paths(self):
        a = self.agent
        names = set(a.hooks.watch_paths)
        for source in (a.hooks.base, a.hooks.local):
            for group in source.get("FileChanged", []):
                for name in (group.get("matcher") or "").split("|"):
                    if name and Path(name).name == name and name not in (".", ".."):
                        names.add(a.policy.cwd / name)
        for p in sorted(names)[:256]:
            if not any(p.is_relative_to(root) for root in a.policy.roots) or p.is_relative_to(
                a.config.home
            ):
                continue
            yield p

    def _configs(self):
        a = self.agent
        c = a.config
        if c.safe or c.bare or c.restricted:
            return {}
        result = {}
        places = [
            (c.home, "user_settings"),
            (c.root / ".claude", "project_settings"),
            (c.root / ".kiso", "project_settings"),
        ]
        if c.data.get("importClaudeUserSettings"):
            places.append((Path.home() / ".claude", "user_settings"))
        for root, scope in places:
            if root.is_symlink():
                continue
            for fn, source in (("settings.json", scope), ("settings.local.json", "local_settings")):
                p = root / fn
                result[p] = (source, _state(p))
            for kind in ("skills", "agents", "commands"):
                directory = root / kind
                if directory.is_symlink() or not directory.is_dir():
                    continue
                for i, p in enumerate(directory.rglob("*.md")):
                    if i >= 500:
                        break
                    result[p] = ("skills", _state(p))
        return result

    def reset(self):
        self.files = {p: _state(p) for p in self._paths()}
        self.settings = self._configs()
        self.initialized = True
        self.dirty = False

    def changed(self):
        return any(_state(p) != v for p, v in self.files.copy().items())

    def poll(self, *, config=False, written=None):
        if not self.initialized:
            return
        a = self.agent
        changed = []
        previous = self.files
        self.files = {p: _state(p) for p in self._paths()}
        for p, now in self.files.items():
            before = previous.get(p, now)
            if before != now:
                changed.append(
                    (p, "add" if before is None else "unlink" if now is None else "change")
                )
        if written is not None and written not in self.files:
            changed.append((written, "change"))
        for p, event in changed:
            a.hooks.fire("FileChanged", p.name, file_path=str(p), event=event)
        if not config:
            return
        before, self.settings = self.settings, self._configs()
        reload_docs = False
        for p in sorted(set(before) | set(self.settings)):
            if before.get(p) == self.settings.get(p):
                continue
            source = (self.settings.get(p) or before[p])[0]
            hook = a.hooks.fire("ConfigChange", source, source=source, file_path=str(p))
            if hook.blocked:
                a.extensions.blocked_paths.add(p)
                a.emit(
                    {
                        "type": "system",
                        "subtype": "warning",
                        "message": "Reload blocked: " + hook.reason,
                    }
                )
            elif source == "skills":
                a.extensions.blocked_paths.discard(p)
                reload_docs = True
            else:
                self.dirty = True
                a.emit(
                    {
                        "type": "system",
                        "subtype": "warning",
                        "message": f"Settings changed: {p}. Restart to apply executable and permission settings.",
                    }
                )
        if reload_docs:
            a.extensions.refresh_documents()
            a.emit(
                {
                    "type": "system",
                    "subtype": "commands_changed",
                    "commands": [
                        {"name": k, "description": d.description}
                        for k, d in a.extensions.available(manual=True).items()
                    ],
                }
            )
