"""Edit the user's named model profiles. Never serialize resolved API credentials."""

from __future__ import annotations

from .config import ALIASES, BACKENDS, Config
from .util import KisoError, load_json, safe_name, save_json, secure_dir


def summary(route):
    return {
        "active": route.name,
        "backend": route.backend,
        "model": route.model,
        "baseUrl": route.base,
        "apiKeyEnv": route.key_env,
        "credentialPresent": bool(route.key or route.aws_credentials),
        "usesKeyHelper": bool(route.key_helper),
        "awsSigV4": bool(route.aws_region),
        "contextWindow": route.window,
        "maxTokens": route.max_tokens,
        "stream": route.stream,
        "toolFormat": route.options.get("toolFormat", "native"),
        "planModel": route.plan_model,
        "prices": route.prices,
    }


def _profile(c, ns, route):
    if not ns.model or not ns.backend:
        raise KisoError("Use models add NAME --backend BACKEND --model ID")
    if ns.backend in c.data.get("profiles", {}) or ns.backend not in {*BACKENDS, *ALIASES}:
        raise KisoError("Select a built-in backend when adding a profile")
    if ns.script or ns.demo or route.backend == "script":
        raise KisoError("Use --backend demo for a persistent offline profile")
    # Use explicit arguments only. Never copy headers, environment values, or
    # arbitrary settings from a project, SDK caller or temporary settings file.
    fields = {
        "backend": route.backend,
        "model": route.model,
        "planModel": ns.plan_model or route.plan_model,
        "baseUrl": route.base if ns.base_url else None,
        "apiKeyEnv": ns.api_key_env,
        "maxTokens": ns.max_tokens,
        "contextWindow": ns.context_window,
        "stream": False if ns.no_stream else None,
        "temperature": ns.temperature,
        "toolFormat": ns.tool_format,
        "stripThinking": True if ns.strip_thinking else None,
        "prices": route.prices if ns.prices else None,
        "timeout": ns.timeout,
        "retries": ns.retries,
    }
    if ns.context_window and route.backend == "ollama":
        fields["options"] = {"num_ctx": route.window}
    return {key: value for key, value in fields.items() if value is not None}


def manage(c, ns):
    from .cli import make_route

    parts = ns.prompt
    action = parts[0]
    if len(parts) != 2:
        raise KisoError(
            "Use models add NAME --backend BACKEND --model ID, models default NAME or models remove NAME"
        )
    name = safe_name(parts[1], "profile name")
    path = c.home / "settings.json"
    if path.is_symlink():
        raise KisoError("Refusing a linked user settings file")
    data = load_json(path) if path.is_file() else {}
    profiles = data.setdefault("profiles", {})
    if not isinstance(profiles, dict):
        raise KisoError("profiles must be an object")
    if action == "add":
        if name in {
            *BACKENDS,
            *ALIASES,
            *profiles,
            *data.get("models", {}),
            *c.data.get("profiles", {}),
        }:
            raise KisoError("Profile already exists or would shadow a built-in name or model alias")
        route = make_route(c, ns)
        fields = _profile(c, ns, route)
        profiles[name] = fields
        # Check that the saved settings resolve to the same adapter and model.
        validate = Config.load(c.cwd, home=c.home, bare=True, settings={"profiles": profiles})
        validate.dotenv = c.dotenv
        saved = validate.route(backend=name)
        if (saved.backend, saved.model, saved.base, saved.key_env) != (
            route.backend,
            route.model,
            route.base,
            route.key_env,
        ):
            raise KisoError(
                "Saved profile would select a different endpoint. Pass --base-url and --api-key-env explicitly."
            )
        result = {"added": name, "profile": fields}
    elif action in ("default", "use"):
        if name == "script" or name not in {*profiles, *BACKENDS, *ALIASES}:
            raise KisoError("Select a built-in backend or saved user profile")
        validate = Config.load(c.cwd, home=c.home, bare=True, settings=data)
        validate.dotenv = c.dotenv
        validate.route(backend=name)
        data.pop("model", None)
        data["backend"] = name
        result = {"default": name}
    elif action == "remove":
        if name not in profiles:
            raise KisoError("Unknown user profile")
        references = [
            data.get("model"),
            data.get("backend"),
            data.get("provider"),
            *data.get("models", {}).values(),
            *(
                v.get("planModel")
                for key, v in profiles.items()
                if key != name and isinstance(v, dict)
            ),
        ]
        if any(isinstance(item, str) and item.partition(":")[0] == name for item in references):
            raise KisoError("Change the default or model alias before removing this profile")
        del profiles[name]
        result = {"removed": name}
    else:
        raise KisoError("Unknown models action")
    secure_dir(c.home)
    save_json(path, data)
    return {**result, "file": str(path)}
