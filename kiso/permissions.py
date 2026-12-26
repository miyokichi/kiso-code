"""Central policy evaluation for the CLI, subagents, hooks and SDK tools."""

from __future__ import annotations

import fnmatch
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from .config import MODES
from .util import Denied, KisoError, split_list

READ = {"Read", "Grep", "Glob", "LSP"}
WRITE = {"Write", "Edit", "NotebookEdit", "MultiEdit"}
SHELL = {"Bash", "PowerShell", "Monitor", "REPL"}
EXEC = SHELL | {
    "CodeHost",
    "WebFetch",
    "WebSearch",
    "EnterWorktree",
    "ExitWorktree",
    "LSP",
    "PushNotification",
    "Workflow",
    "SendUserFile",
    "Artifact",
}
SAFE = {
    "TaskGet",
    "TaskList",
    "TaskCreate",
    "TaskUpdate",
    "TodoWrite",
    "TaskOutput",
    "TaskStop",
    "AskUserQuestion",
    "EnterPlanMode",
    "ListAgents",
    "ListSkills",
    "SearchSkills",
    "ListPlugins",
    "SearchPlugins",
    "ReadNotifications",
    "ToolSearch",
    "Agent",
    "CronList",
    "CronDelete",
    "ReportFindings",
    "EndConversation",
    "SubagentHandback",
    "ListMcpResourcesTool",
    "WaitForMcpServers",
    "ListConnectors",
    "SearchMcpRegistry",
    "SuggestConnectors",
    "SuggestPluginInstall",
    "SuggestSkills",
    "propose_skills",
}
PLAN = (READ - {"LSP"}) | SAFE | {"Skill", "MemoryRead", "ExitPlanMode", "SendMessage", "Advisor"}
# A positive list keeps new executors (including SDK callbacks) out of review
# sessions. Web tools and Workflow still need their normal explicit grants.
REVIEW = {
    "Read",
    "Grep",
    "Glob",
    "MemoryRead",
    "ToolSearch",
    "TaskGet",
    "TaskList",
    "AskUserQuestion",
    "ListAgents",
    "Agent",
    "Workflow",
    "WebFetch",
    "WebSearch",
    "ReportFindings",
    "EndConversation",
    "SubagentHandback",
}
SENSITIVE_NAMES = {
    ".netrc",
    ".npmrc",
    ".pypirc",
    ".git-credentials",
    ".env",
    ".envrc",
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "credentials.json",
    "credentials",
    "auth.json",
}
SENSITIVE_DIRS = {".ssh", ".aws", ".gnupg", ".kube", ".docker", ".azure"}
CONTROL = {
    ".git",
    ".hg",
    ".svn",
    ".kiso",
    ".claude",
    ".vscode",
    ".idea",
    ".github",
    ".gitmodules",
    ".gitattributes",
    ".mcp.json",
    ".bashrc",
    ".zshrc",
    ".profile",
    "CLAUDE.md",
    "AGENTS.md",
}


def secret_file(p: Path):
    name = p.name.lower()
    return (
        name in SENSITIVE_NAMES
        or (
            name.startswith(".env.")
            and name not in {".env.example", ".env.sample", ".env.template"}
        )
        or name.endswith((".key", ".p12", ".pfx", ".pem"))
        or bool(SENSITIVE_DIRS.intersection(part.lower() for part in p.parts))
    )


@lru_cache(maxsize=1024)
def glob_regex(pattern):
    """Translate a git-style glob. Single stars never cross directory boundaries."""
    i, parts = 0, []
    while i < len(pattern):
        if pattern.startswith("**/", i):
            parts.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            parts.append(".*")
            i += 2
        else:
            c = pattern[i]
            if c == "[" and (j := pattern.find("]", i + 1)) > i + 1:
                group = pattern[i + 1 : j]
                invert = group.startswith("!")
                group = group.removeprefix("!") if invert else group
                if group:
                    parts.append(
                        "(?!/)["
                        + ("^" if invert else "")
                        + group.replace("\\", "\\\\").replace("[", "\\[").replace("^", "\\^")
                        + "]"
                    )
                    i = j + 1
                    continue
            parts.append({"*": "[^/]*", "?": "[^/]"}.get(c, re.escape(c)))
            i += 1
    try:
        return re.compile("".join(parts), re.IGNORECASE if os.name == "nt" else 0)
    except re.error as e:
        raise KisoError(f"Invalid glob {pattern!r}") from e


def match_path(pattern, target):
    return bool(glob_regex(pattern).fullmatch(target))


def names_match(pattern, name):
    if pattern.startswith("mcp__") and pattern.count("__") == 1 and name.startswith(pattern + "__"):
        return True
    return fnmatch.fnmatchcase(name, pattern)


@dataclass(frozen=True)
class Rule:
    name: str
    pattern: str | None

    @classmethod
    def parse(cls, raw):
        m = re.fullmatch(r"([\w*?:.-]+)(?:\((.*)\))?", raw)
        if not m:
            raise KisoError(f"Invalid permission rule {raw!r}")
        name, pattern = m.groups()
        if pattern and pattern.endswith(":*"):
            pattern = pattern[:-2] + " *"
        return cls(name, pattern or None)

    def applies(self, name):
        return (
            names_match(self.name, name)
            or self.name == "Read"
            and name in READ
            or self.name == "Edit"
            and name in WRITE
            or self.name == "Bash"
            and name == "Monitor"
        )


@dataclass(frozen=True)
class Decision:
    action: str
    reason: str
    locked: bool = False


def _shell_match(pattern, command, permit):
    command = command.strip()
    if command == pattern:
        return True
    # A wildcard approval is never extended across shell syntax. Even a literal
    # match is only a policy hint, not execution isolation.
    if permit and re.search(r"[;&|\r\n$`<>\\(){}]", command):
        return False
    for part in [command] if permit else [command, *re.split(r"[;&|\r\n]+", command)]:
        part = part.strip()
        if pattern.endswith(" *") and pattern.count("*") == 1 and part == pattern[:-2]:
            return True
        if re.fullmatch(".*".join(map(re.escape, pattern.split("*"))), part, flags=re.DOTALL):
            return True
    return False


class Policy:
    def __init__(self, config, *, mode=None, allow=(), ask=(), deny=(), tools=None, additional=()):
        settings = config.data.get("permissions", {})
        self.mode = mode or settings.get("defaultMode", "default")
        self.home, self.cwd, self.root = config.home, config.cwd, config.root
        self.credential_path = config.dotenv.path if config.dotenv else None
        # Exact names only. A panel preference can narrow the configured policy,
        # never authorize a tool or accidentally match an entire rule group.
        self.tool_modes = dict(config.data.get("toolModes", {}))
        self.roots = config.roots(additional)
        self.restricted = config.restricted
        self.classify_all_shell = config.data.get("autoMode", {}).get("classifyAllShell", False)
        self.disable_bypass = settings.get("disableBypassPermissionsMode") in (True, "disable")
        self.set_mode(self.mode)
        self.rules = {}
        for action, extra in (("deny", deny), ("ask", ask), ("allow", allow)):
            self.rules[action] = [
                Rule.parse(s) for s in split_list([settings.get(action, []), extra])
            ]
        self.filters = []
        if tools is not None and tools != "default":
            self.filters.append(split_list(tools))
        self.once = set()
        self.plan_lock = False
        self.review = False

    def set_mode(self, mode):
        if mode not in MODES:
            raise KisoError("Unknown permission mode: " + str(mode))
        if mode == "bypassPermissions" and self.disable_bypass:
            raise Denied("Bypass permissions disabled in settings")
        if getattr(self, "plan_lock", False) and mode != "plan":
            raise Denied("A parent session has required plan mode")
        self.mode = mode

    def child(self, tools=None, deny=(), mode=None):
        import copy

        result = copy.copy(self)
        result.roots = list(self.roots)
        result.filters = list(self.filters)
        result.rules = {k: list(v) for k, v in self.rules.items()}
        result.once = set(self.once)
        result.rules["deny"].extend(Rule.parse(s) for s in split_list(deny))
        if tools is not None and tools != "default":
            result.filters.append(split_list(tools))
        if self.mode == "plan" or mode == "plan":
            result.mode, result.plan_lock = "plan", True
        elif mode in ("dontAsk", "default") and self.mode != "dontAsk":
            result.mode = mode
        return result

    def visible(self, name):
        if self.tool_modes.get(name) == "deny":
            return False
        if self.review and name not in REVIEW or self.mode == "plan" and name not in PLAN:
            return False
        if self.restricted and (name in EXEC or name.startswith("mcp__")):
            return False
        if not all(any(names_match(p, name) for p in group) for group in self.filters):
            return False
        return not any(r.applies(name) and r.pattern is None for r in self.rules["deny"])

    def resolve(self, value, *, write=False):
        try:
            raw = self.cwd / Path(value).expanduser()
            target = raw.resolve()
            lexical = Path(os.path.abspath(raw))
        except (ValueError, RuntimeError, OSError, TypeError) as e:
            raise Denied(f"Invalid path: {e}") from e
        for p in (lexical, target):
            if not any(p.is_relative_to(root) for root in self.roots):
                raise Denied(f"Outside working directories: {p}. Use --add-dir to grant access.")
            if p.is_relative_to(self.home):
                raise Denied("Kiso's private state is not available to file tools")
            if ".git" in p.parts:
                raise Denied("Direct access to .git is disabled")
        if write and (raw.is_symlink() or lexical != target):
            raise Denied(f"Write to the real path rather than the symlink: {target}")
        return target

    def _path_match(self, pattern, p):
        if pattern.startswith("//"):
            root, pattern = Path(p.anchor), pattern[2:]
        elif pattern.startswith("~/"):
            root, pattern = Path.home(), pattern[2:]
        elif pattern.startswith("/"):
            root, pattern = self.root, pattern[1:]
        else:
            root, pattern = self.cwd, pattern.removeprefix("./")
        rel = os.path.relpath(p, root).replace(os.sep, "/")
        if pattern.endswith("/"):
            pattern += "**"
        return match_path(pattern, rel) or (pattern.endswith("/**") and rel == pattern[:-3])

    def match(self, rule, name, args, *, permit=False):
        if not rule.applies(name):
            return False
        p = rule.pattern
        # Blanket grants (including grants within active skills) bypass
        # the classifier in other modes only.
        if (
            permit
            and name in SHELL
            and self.mode == "auto"
            and (self.classify_all_shell or not p or "*" in p or p == "run_in_background:true")
        ):
            return False
        if not p:
            return True
        if name in READ | WRITE:
            raw = self.cwd / Path(file_arg(args)).expanduser()
            return any(self._path_match(p, x) for x in (Path(os.path.abspath(raw)), raw.resolve()))
        if name in SHELL:
            if p == "run_in_background:true":
                return args.get("run_in_background", False)
            return _shell_match(p, args.get("command", args.get("code", "")), permit)
        if name == "WebFetch":
            host = urlsplit(args.get("url", "")).hostname or ""
            return fnmatch.fnmatchcase(host.lower(), p.removeprefix("domain:").lower())
        if name == "CodeHost":
            return fnmatch.fnmatchcase(args.get("action", ""), p)
        if name == "Skill":
            return fnmatch.fnmatchcase(args.get("skill", ""), p.removesuffix(" *"))
        if name == "Agent":
            if ":" in p:
                k, v = p.split(":", 1)
                return fnmatch.fnmatchcase(str(args.get(k, "")).lower(), v.lower())
            return fnmatch.fnmatchcase(args.get("subagent_type", "general-purpose"), p)
        return False

    def decision(self, name, args, *, internal=False):
        if not internal and not self.visible(name):
            return Decision("deny", f"{name} is disabled or outside the tool list", True)
        if self.mode == "plan" and name not in PLAN:
            return Decision("deny", f"{name} cannot run in plan mode", True)
        protected = name == "CodeHost" and args.get("action") != "read"
        if name in READ | WRITE:
            value = file_arg(args)
            path = self.resolve(value, write=name in WRITE)
            protected = (
                secret_file(path)
                or path == self.credential_path
                or secret_file(self.cwd / Path(value))
                or (name in WRITE and bool(CONTROL.intersection(path.parts)))
            )
            if name in WRITE and any(self.match(r, "Read", args) for r in self.rules["deny"]):
                return Decision("deny", "Read denied for this path", True)
        for action in ("deny", "ask", "allow"):
            if action == "ask" and self.tool_modes.get(name) == "ask":
                return Decision("ask", f"Always confirm {name}", True)
            if any(self.match(r, name, args, permit=action == "allow") for r in self.rules[action]):
                if action == "allow" and (protected or name == "ExitPlanMode"):
                    break
                return Decision(action, f"{action} rule for {name}", action != "allow")
        if protected or name == "ExitPlanMode":
            return Decision("ask", "Sensitive path or approval required", True)
        if name in SAFE or name in (READ - {"LSP"}) or name in {"MemoryRead", "Skill"}:
            return Decision("allow", "Local read or bookkeeping")
        if name in WRITE and self.mode in ("acceptEdits", "auto"):
            return Decision("allow", self.mode)
        if self.mode == "bypassPermissions":
            return Decision("allow", self.mode)
        return Decision("ask", "Approval required")

    def readable(self, value, *, internal=False):
        """Implicit reads (search, attachments, rules) never trigger prompts."""
        try:
            path = self.resolve(value)
            return self.decision(
                "Read", {"file_path": str(value)}, internal=internal
            ).action == "allow" and not secret_file(path)
        except (OSError, Denied):
            return False


def file_arg(args):
    return (
        args.get("file_path")
        or args.get("notebook_path")
        or args.get("filePath")
        or args.get("path")
        or "."
    )
