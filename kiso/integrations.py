"""Opt-in IDE and browser bridges and local extension recommendations."""

from __future__ import annotations

from .marketplace import manage as marketplace
from .util import KisoError, clip, dumps, safe_name, secure_dir, uid


def bridge_names(servers, kind):
    defaults = {
        "chrome": {"chrome", "chrome-devtools", "claude-in-chrome"},
        "ide": {"ide", "vscode", "jetbrains"},
    }
    return [
        name
        for name, spec in servers.items()
        if spec.get("integration") == kind or name in defaults[kind]
    ]


def configure(config, servers):
    """Apply explicit flags to a private copy. Never discover desktop credentials."""
    servers = {k: dict(v) for k, v in servers.items()}
    for kind in ("chrome", "ide"):
        flag = config.integrations.get(kind)
        if flag is None:
            continue
        matches = bridge_names(servers, kind)
        if flag is False:
            for key in matches:
                servers.pop(key)
            continue
        if len(matches) > 1:
            raise KisoError(
                f"--{kind} requires exactly one matching MCP bridge. Found {', '.join(matches)}"
            )
        if matches:
            servers[matches[0]]["disabled"] = False
        elif kind == "chrome":
            raise KisoError("Configure a browser MCP server with integration=chrome first")
    return servers


def status(agent, kind):
    names = bridge_names(agent.mcp.servers, kind)
    data = {"mcp": {k: v for k, v in agent.mcp.status().items() if k in names}}
    if kind == "ide":
        data.update(
            language_servers=list(agent.languages.servers), running=list(agent.languages.clients)
        )
    return data


def connect(agent, kind, action="enable"):
    if agent.config.safe or agent.config.restricted:
        raise KisoError("Integrations disabled")
    if action not in ("enable", "disable", "reconnect"):
        raise KisoError(f"Use /{kind} enable, disable or reconnect")
    if agent.config.integrations.get(kind) is False:
        raise KisoError("Integration disabled for this session")
    names = bridge_names(agent.mcp.servers, kind)
    if len(names) == 1:
        name = names[0]
        if action != "enable" or name not in agent.mcp.clients:
            agent.mcp.toggle(name, action != "disable")
    elif not names and kind == "ide" and len(agent.languages.servers) == 1:
        if action != "enable":
            agent.languages.close()
        if action != "disable":
            agent.languages.connect()
    else:
        raise KisoError(f"Configure exactly one {kind} bridge in mcpServers or use /mcp")
    return status(agent, kind)


def channels(agent):
    result = []
    for key in agent.options.channels:
        if key.startswith("plugin:"):
            prefix = key.removeprefix("plugin:").partition("@")[0] + "_"
            result.extend(k for k in agent.extensions.mcp if k.startswith(prefix))
        else:
            result.append(key.removeprefix("server:"))
    return list(dict.fromkeys(result))


def registry(agent, kind):
    """Only expose safe metadata. Never send installation arguments or credentials."""
    if kind == "connectors":
        items = agent.config.data.get("connectorRegistry", {})
        return {
            name: clip(str(item.get("description", "") if isinstance(item, dict) else item), 500)
            for name, item in items.items()
        }
    if kind == "plugins":
        _, items = marketplace(dict(agent.config.data), agent.policy.cwd, ["list"])
        return {
            name: clip(info["description"], 500)
            for name, info in items.items()
            if info.get("path") and name.split("@")[0] not in agent.extensions.plugins
        }
    return {name: doc.description for name, doc in agent.extensions.available(manual=True).items()}


SUGGESTIONS = {
    "SuggestConnectors": "connectors",
    "SuggestPluginInstall": "plugins",
    "SuggestSkills": "skills",
}


class Proposals:
    """Model suggestions are ephemeral and carry no permission to install anything."""

    def __init__(self, agent):
        self.agent = agent
        self.items = {}

    def propose(self, kind, params):
        a = self.agent
        if len(self.items) >= 40:
            raise KisoError("Too many proposals in this session")
        key = uid()[:8]
        if kind == "propose_skills":
            slug = safe_name(params["name"], "skill name")
            body = params["instructions"]
            if not body.strip() or len(body) > 30000 or "!`" in body or "```!" in body:
                raise KisoError(
                    "Use plain skill text without command substitutions (up to 30,000 characters)"
                )
            entry = {
                "kind": "skill_draft",
                "name": slug,
                "description": clip(params["description"], 480),
                "instructions": body,
            }
        else:
            category = SUGGESTIONS[kind]
            items = registry(a, category)
            names = list(dict.fromkeys(params["names"]))
            for name in names:
                if name not in items:
                    raise KisoError(f"Unknown {category} entry {name}")
            entry = {"kind": category, "names": names, "reason": clip(params["reason"], 2000)}
        self.items[key] = entry
        a.emit(
            {
                "type": "notification",
                "title": "Suggestion · /suggestions " + key,
                "message": clip(dumps(entry, True), 1500),
                "proposal_id": key,
            }
        )
        return {"id": key, "status": "awaiting human review", "installed": False}

    def command(self, text, confirm):
        if not text:
            return self.items.copy()
        action, _, key = text.partition(" ")
        if not key:
            key, action = action, "show"
        if key not in self.items:
            raise KisoError("Choose a proposal ID from /suggestions")
        entry = self.items[key]
        if action == "dismiss":
            del self.items[key]
            return "Dismissed"
        if action == "show":
            return entry
        if action != "save" or entry["kind"] != "skill_draft":
            raise KisoError(
                "Only skill drafts can be saved. Review other suggestions and install manually."
            )
        a = self.agent
        if a.config.safe or a.config.restricted or not a.store.persist:
            raise KisoError("Saving user skills is disabled here")
        name = entry["name"]
        if name in a.extensions.skills:
            raise KisoError("Choose a new skill name")
        if not confirm("Save this manual-only user skill?\n" + dumps(entry, True)):
            return "Cancelled"
        folder = a.config.home / "skills" / name
        if folder.resolve() != folder:
            raise KisoError("Refusing linked skill directory")
        secure_dir(a.config.home)
        folder.mkdir(mode=0o700, parents=True, exist_ok=False)
        header = {
            "name": name,
            "description": entry["description"],
            "disable-model-invocation": True,
        }
        path = folder / "SKILL.md"
        with path.open("x", encoding="utf-8") as f:
            path.chmod(0o600)
            f.write("---\n" + dumps(header) + "\n---\n" + entry["instructions"] + "\n")
        del self.items[key]
        a.extensions.refresh_documents()
        return str(path)
