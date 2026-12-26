"""Configuration, explicit trust boundaries and model routing."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from .dotenv import EnvFile
from .model_policy import CLAUDE_APIS, POLICY_KEYS, ModelPolicy
from .util import Denied, KisoError, deep_merge, load_json, number, secure_dir, split_list

if TYPE_CHECKING:
    from .codehost import CodeHost

MODES = ("default", "acceptEdits", "plan", "auto", "dontAsk", "bypassPermissions")
# backend -> default base, API key variable, default model, environment prefix
BACKENDS = {
    "anthropic": (
        "https://api.anthropic.com",
        "ANTHROPIC_API_KEY",
        "claude-sonnet-4-6",
        "ANTHROPIC",
    ),
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY", "gpt-4.1", "OPENAI"),
    "responses": ("https://api.openai.com/v1", "OPENAI_API_KEY", "gpt-5", "OPENAI"),
    "gemini": (
        "https://generativelanguage.googleapis.com/v1beta",
        "GEMINI_API_KEY",
        "gemini-2.5-flash",
        "GEMINI",
    ),
    "ollama": ("http://127.0.0.1:11434", "", "qwen3:8b", "OLLAMA"),
    "bedrock": (
        "",
        "AWS_BEARER_TOKEN_BEDROCK",
        "us.anthropic.claude-sonnet-4-6",
        "ANTHROPIC_BEDROCK",
    ),
    "vertex": ("", "VERTEX_ACCESS_TOKEN", "claude-sonnet-4-6", "ANTHROPIC_VERTEX"),
    "foundry": ("", "ANTHROPIC_FOUNDRY_API_KEY", "claude-sonnet-4-6", "ANTHROPIC_FOUNDRY"),
    "demo": ("", "", "demo", "KISO_DEMO"),
    "script": ("", "", "script", "KISO_SCRIPT"),
}
ALIASES = {
    "claude": "anthropic",
    "openai-compatible": "openai",
    "google": "gemini",
    "openai-responses": "responses",
    "chat": "openai",
}
MODEL_ALIASES = {
    "fable": ("ANTHROPIC_DEFAULT_FABLE_MODEL", "claude-fable-5-2"),
    "sonnet": ("ANTHROPIC_DEFAULT_SONNET_MODEL", "claude-sonnet-5-6"),
    "opus": ("ANTHROPIC_DEFAULT_OPUS_MODEL", "claude-opus-5-6"),
    "haiku": ("ANTHROPIC_DEFAULT_HAIKU_MODEL", "claude-haiku-5-5"),
}


def _cloud_urls(kind, opts, url, getenv):
    """Return final and default endpoints. Only validated names enter a hostname."""

    def identifier(value, label):
        if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,62}", value):
            raise KisoError(f"Set a valid {label} for {kind}")
        return value

    if kind == "bedrock":
        region = identifier(
            opts.get("region")
            or getenv("AWS_REGION")
            or getenv("AWS_DEFAULT_REGION")
            or "us-east-1",
            "AWS_REGION",
        )
        domain = "amazonaws.com.cn" if region.startswith("cn-") else "amazonaws.com"
        default = f"https://bedrock-runtime.{region}.{domain}"
        return url or default, default
    if kind == "foundry":
        name = opts.get("resource") or getenv("ANTHROPIC_FOUNDRY_RESOURCE")
        if not name and url:
            return url, ""
        name = identifier(name, "ANTHROPIC_FOUNDRY_RESOURCE")
        default = f"https://{name}.services.ai.azure.com/anthropic"
        return url or default, default
    region = identifier(
        opts.get("region") or getenv("CLOUD_ML_REGION", "global"), "CLOUD_ML_REGION"
    )
    host = (
        "aiplatform.googleapis.com"
        if region == "global"
        else f"aiplatform.{region}.rep.googleapis.com"
        if region in ("us", "eu")
        else f"{region}-aiplatform.googleapis.com"
    )
    default = f"https://{host}/v1"
    if not url.endswith("/publishers/anthropic"):
        project = identifier(
            opts.get("project")
            or getenv("ANTHROPIC_VERTEX_PROJECT_ID")
            or getenv("GOOGLE_CLOUD_PROJECT"),
            "ANTHROPIC_VERTEX_PROJECT_ID",
        )
        url = (url or default).rstrip(
            "/"
        ) + f"/projects/{project}/locations/{region}/publishers/anthropic"
    return url, default


def validate_endpoint(url: str, *, allow_http=False):
    try:
        p = urlsplit(url)
        _ = p.port
    except ValueError as e:
        raise KisoError("Invalid endpoint address") from e
    if (
        not p.hostname
        or p.username is not None
        or p.password is not None
        or p.fragment
        or p.query
        or any(x.isspace() for x in url)
    ):
        raise KisoError("Use a base URL without credentials, query parameters or fragments")
    if p.scheme == "http" and (allow_http or p.hostname in {"127.0.0.1", "::1", "localhost"}):
        return
    if p.scheme != "https":
        raise KisoError("Use HTTPS or a loopback HTTP endpoint")


def loopback_url(url: str) -> bool:
    """Match a numeric loopback authority without relying on DNS or hosts files."""
    try:
        parsed = urlsplit(url)
        return (
            parsed.scheme in ("http", "https")
            and bool(re.fullmatch(r"(127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?", parsed.netloc))
            and parsed.port != 0
        )
    except (ValueError, TypeError):
        return False


@dataclass(frozen=True)
class Route:
    backend: str
    model: str
    base: str = ""
    key_env: str = ""
    key: str = field(default="", repr=False)
    headers: dict = field(default_factory=dict, repr=False)
    stream: bool = True
    timeout: float = 120
    retries: int = 2
    max_tokens: int = 8192
    window: int = 128000
    prices: list[float] | None = None
    label: str = ""
    options: dict = field(default_factory=dict, repr=False)
    key_helper: object | None = field(default=None, repr=False, compare=False)
    aws_region: str = ""
    aws_credentials: object | None = field(default=None, repr=False, compare=False)
    plan_model: str | None = None

    @property
    def name(self):
        return f"{self.label or self.backend}:{self.model}"

    @property
    def native_scope(self):
        # Vendor-specific signatures only go back to the originating endpoint.
        identity = [self.backend, self.name, self.base, self.key_env, self.options.get("accountId")]
        if self.aws_region:
            identity.extend(["awsSigV4", self.aws_region])
        return identity + [self.key_helper.purpose] if self.key_helper else identity

    def change(self, **kw):
        return replace(self, **kw)

    def metadata(self):
        return {
            "route": self.name,
            "endpoint": self.base,
            "key_env": self.key_env,
            "credential_helper": self.key_helper is not None,
            "aws_region": self.aws_region,
            "account_id": self.options.get("accountId"),
            "backend": self.backend,
            "tool_format": self.options.get("toolFormat", "native"),
            "strip_thinking": bool(self.options.get("stripThinking")),
        }

    def auth_required(self):
        return bool(
            self.key_env
            and not self.key
            and not self.key_helper
            and not self.aws_credentials
            and not self.options.get("anonymous")
            and urlsplit(self.base).hostname not in {"127.0.0.1", "localhost", "::1"}
        )


def home_dir(path=None):
    return Path(path or os.getenv("KISO_HOME", "~/.kiso")).expanduser().resolve()


def find_root(cwd: Path):
    for p in [cwd, *cwd.parents]:
        if (p / ".git/HEAD").is_file() or (p / ".git").is_file():
            return p
    return cwd


def _source(path, loaded):
    if not path.is_file():
        return {}
    loaded.append(str(path))
    return load_json(path, label=str(path))


@dataclass
class Config:
    cwd: Path
    root: Path
    home: Path
    data: dict
    trusted: bool
    sources: list[str]
    warnings: list[str]
    bare: bool = False
    safe: bool = False
    restricted: bool = False
    secret_vars: set = field(default_factory=set, repr=False)
    environment: dict = field(default_factory=dict, repr=False)
    integrations: dict = field(default_factory=dict)
    key_helpers: dict = field(default_factory=dict, repr=False, compare=False)
    code_host: CodeHost | None = field(default=None, init=False, repr=False)
    local_models_only: bool = False
    dotenv: EnvFile | None = field(default=None, repr=False, compare=False)
    user_settings: bool = True
    env_enabled: bool = True

    def __post_init__(self):
        if not isinstance(self.data.get("localModelsOnly", False), bool):
            raise KisoError("localModelsOnly must be a boolean")
        self.local_models_only = self.local_models_only or self.data.get("localModelsOnly", False)
        if not (self.safe or self.restricted) and self.data.get("codeHost"):
            from .codehost import CodeHost

            self.code_host = CodeHost.load(self.data["codeHost"])
            self.secret_vars.add(self.code_host.variable)

    def getenv(self, key, default=None):
        return self.environment[key] if key in self.environment else os.getenv(key, default)

    def secret(self, key, default=None):
        """Only resolve credential names. Never import a project's environment."""
        value = self.getenv(key)
        if value or not self.dotenv:
            return value if value is not None else default
        return self.dotenv.get(key, default)

    def api_key(self, key):
        if not key:
            return ""
        return self.secret(key) or self.credentials().get(key, "")

    def auth_source(self, route):
        if route.key_helper:
            return route.key_helper.purpose
        if route.aws_credentials:
            return "AWS environment" if self.getenv("AWS_ACCESS_KEY_ID") else ".env"
        if not route.key or not route.key_env:
            return "none"
        if self.getenv(route.key_env):
            return "environment"
        if self.dotenv and self.dotenv.get(route.key_env):
            return ".env"
        return "local file"

    @classmethod
    def load(
        cls,
        cwd=None,
        *,
        home=None,
        trust=False,
        settings=None,
        bare=False,
        safe=False,
        restricted=False,
        local_models_only=False,
        env_file=None,
        sources="user,project,local",
    ):
        cwd = Path(cwd or os.getcwd()).expanduser().resolve(strict=True)
        if not cwd.is_dir():
            raise KisoError(f"Missing directory: {cwd}")
        root, home = find_root(cwd), home_dir(home)
        if home == root:
            raise KisoError("KISO_HOME must be separate from the workspace root")
        used, warnings = [], []
        enabled = set(split_list(sources))
        if enabled - {"user", "project", "local"}:
            raise KisoError(f"Invalid setting sources: {sources}")
        data = {}
        if "user" in enabled and not bare:
            data = _source(home / "settings.json", used)
            if data.get("importClaudeUserSettings") and not safe:
                compat = _source(Path.home() / ".claude/settings.json", used)
                data = deep_merge(compat, data, lists=True)
        trusted = bool(trust or str(root) in data.get("trustedProjects", []))
        # Untrusted repositories cannot select hosts/models, add roots or run programs.
        if not bare and not safe:
            for scope, fn in (("project", "settings.json"), ("local", "settings.local.json")):
                if scope not in enabled:
                    continue
                for d in (".claude", ".kiso"):
                    path = root / d / fn
                    if not path.is_file():
                        continue
                    if not trusted or not path.resolve().is_relative_to(root):
                        warnings.append(f"Untrusted settings ignored: {path}")
                        continue
                    extra = _source(path, used)
                    for key in (
                        "disabledSkills",
                        "toolModes",
                        "disabledPlugins",
                        "mcpTokens",
                        "profiles",
                        "backend",
                        "apiKeyEnv",
                        "apiKeyHelper",
                        "apiKeyHelperTtlMs",
                        "awsCredentialExport",
                        "baseUrl",
                        "trustedProjects",
                        "model",
                        "fallbackModel",
                        "prices",
                        "provider",
                        "auth",
                        "models",
                        "codeMode",
                        "codeHost",
                        "localModelsOnly",
                        "environments",
                        "remoteEnvironment",
                        "voiceCommand",
                        "autoMode",
                        "autoClassifier",
                        "verifyCommand",
                        "routing",
                        *POLICY_KEYS,
                    ):
                        extra.pop(key, None)
                    data = deep_merge(data, extra, lists=True)
        if settings is not None:
            data = deep_merge(data, load_json(settings, label="--settings"), lists=True)
            used.append("--settings")
        if safe or restricted:
            for field_name in (
                "hooks",
                "mcpServers",
                "plugins",
                "statusLine",
                "lspServers",
                "enabledPlugins",
                "agents",
                "env",
                "workflows",
                "codeMode",
                "codeHost",
                "autoClassifier",
            ):
                data.pop(field_name, None)
        for name in (
            "permissions",
            "profiles",
            "hooks",
            "mcpServers",
            "mcpTokens",
            "agents",
            "env",
            "models",
            "sandbox",
            "lspServers",
            "marketplaces",
            "connectorRegistry",
            "codeHost",
            "environments",
            "autoMode",
        ):
            if not isinstance(data.get(name, {}), dict):
                raise KisoError(f"{name} must be an object in settings")
        if "autoMode" in data:
            from .auto_mode import effective

            effective(data["autoMode"])
        modes = data.get("toolModes", {})
        if not isinstance(modes, dict) or any(v not in ("ask", "deny") for v in modes.values()):
            raise KisoError("toolModes must map tool names to ask or deny")
        for key in ("disabledSkills", "disabledPlugins"):
            if not isinstance(data.get(key, []), list) or not all(
                isinstance(name, str) for name in data.get(key, [])
            ):
                raise KisoError(f"{key} must be an array of names")
        if not isinstance(data.get("autoClassifier", False), bool):
            raise KisoError("autoClassifier must be a boolean")
        if restricted:
            data["disableAllHooks"] = True
        ModelPolicy(data)
        if env_file is None and (safe or bare or "local" not in enabled):
            env_file = False
        return cls(
            cwd,
            root,
            home,
            data,
            trusted,
            used,
            warnings,
            bare,
            safe,
            restricted,
            local_models_only=local_models_only,
            dotenv=EnvFile.load(root, env_file, warnings),
            user_settings="user" in enabled and not bare,
            env_enabled=env_file is not False,
        )

    def model_policy(self, route):
        profile = self.data.get("profiles", {}).get(route.label, {})
        return ModelPolicy(self.data, route.backend, profile)

    def require_model(self, route):
        self.require_endpoint(route.backend, route.base)
        if route.backend not in ("demo", "script"):
            self.model_policy(route).require(route.model)

    def require_endpoint(self, backend, base):
        if self.local_models_only and backend not in ("demo", "script") and not loopback_url(base):
            raise Denied(
                "Local models only. Use 127.0.0.1 or [::1] for the model endpoint. "
                "For a local hostname, specify the numeric address with --base-url."
            )

    def selectable(self, key="profiles"):
        """Names offered in pickers. Do not probe endpoints or run credential helpers."""
        choices = self.data.get(key, {})
        if (
            not self.local_models_only
            and not POLICY_KEYS.intersection(self.data)
            and not any(
                isinstance(spec, dict) and POLICY_KEYS.intersection(spec)
                for spec in self.data.get("profiles", {}).values()
            )
        ):
            return list(choices)
        selected = []
        for name in choices:
            try:
                if key == "profiles":
                    self.route(backend=name)
                else:
                    self.route(model=name)
            except KisoError:
                continue
            selected.append(name)
        return selected

    def filter_models(self, route, result):
        if route.backend in ("demo", "script"):
            return result
        rules = self.model_policy(route)
        return {**result, "models": [m for m in result["models"] if not rules.blocked_by(m["id"])]}

    def roots(self, additional=()):
        dirs = self.data.get("permissions", {}).get("additionalDirectories", [])
        if not isinstance(dirs, list):
            raise KisoError("additionalDirectories must be an array")
        result = [self.root]
        for path in [*dirs, *additional]:
            path = (self.cwd / Path(path).expanduser()).resolve()
            if not path.is_dir():
                raise KisoError(f"Invalid working directory: {path}")
            if path not in result:
                result.append(path)
        return result

    def restored_route(self, meta, *, allow_account_switch=False):
        """A missing local profile must never silently select a public host."""
        previous = meta.get("route")
        if not previous:
            return self.route()
        if previous.startswith("script:"):
            raise KisoError("To resume a scripted session, specify --script FILE or --backend NAME")
        backend, _, model = previous.partition(":")
        # The stored value is a resolved ID. It is not a new alias, even when
        # its first component happens to match a backend or profile name.
        route = self.route(backend=backend, model=model, literal=True)
        if (
            meta.get("endpoint", route.base) != route.base
            or meta.get("key_env", route.key_env) != route.key_env
            or bool(meta.get("credential_helper")) != bool(route.key_helper)
            or meta.get("aws_region", "") != route.aws_region
            or meta.get("backend", route.backend) != route.backend
        ):
            raise KisoError(
                "The saved API endpoint or credential profile differs. Re-select --backend "
                "and --base-url explicitly before sending this conversation."
            )
        check_account(meta, route, allow_account_switch)
        opts = dict(route.options)
        if "tool_format" in meta:
            opts["toolFormat"] = meta["tool_format"]
        if "strip_thinking" in meta:
            opts["stripThinking"] = meta["strip_thinking"]
        return route.change(options=opts)

    def qualified(self, model):
        """Distinguish a route specification from a model ID such as qwen3:8b."""
        if not isinstance(model, str):
            return False
        value = self.data.get("models", {}).get(model, model)
        if not isinstance(value, str):
            raise KisoError("Model aliases must be strings")
        profiles = self.data.get("profiles", {})
        prefix, sep, _ = value.partition(":")
        return value in profiles or bool(
            sep and (prefix in profiles or prefix in BACKENDS or prefix in ALIASES)
        )

    def related_route(self, current, model, *, literal=False):
        """An unqualified change stays on the current server, including CLI overrides."""
        if not literal and self.qualified(model):
            return self.route(model=model)
        label = current.label or current.backend
        candidate = self.route(
            model=model,
            backend=label,
            base_url=current.base,
            key_env=current.key_env,
            literal=literal,
        )
        configured = current.options.get("prices", self.data.get("prices"))
        return current.change(
            model=candidate.model,
            plan_model=candidate.plan_model,
            prices=candidate.prices if isinstance(configured, dict) else current.prices,
        )

    def credentials(self):
        path = self.home / "credentials.json"
        if self.bare or path.is_symlink() or not path.is_file():
            return {}
        return load_json(path, label="local credentials")

    def route(
        self,
        model=None,
        backend=None,
        *,
        base_url=None,
        key_env=None,
        stream=None,
        timeout=None,
        retries=None,
        max_tokens=None,
        prices=None,
        literal=False,
        for_discovery=False,
    ) -> Route:
        data = self.data
        profiles = data.get("profiles", {})
        if literal and (not backend or not isinstance(model, str) or not model.strip()):
            raise KisoError("A literal model ID needs a backend and nonempty model name")
        choice = (
            backend or self.getenv("KISO_BACKEND") or data.get("backend") or data.get("provider")
        )
        # Never choose a public service implicitly just because an API key exists.
        if self.local_models_only and not choice:
            choice = "ollama"
        if not choice and not (model and self.qualified(model)):
            hosted = [
                k
                for k in ("bedrock", "vertex", "foundry")
                if self.getenv("CLAUDE_CODE_USE_" + k.upper(), "").lower() in ("true", "1")
            ]
            if len(hosted) > 1:
                raise KisoError("Select a single cloud platform using --backend")
            choice = hosted[0] if hosted else None
        model = model or (None if backend else self.getenv("KISO_MODEL") or data.get("model"))
        if model and not isinstance(model, str):
            raise KisoError("model must be a string")
        if not literal and model in (data.get("models") or {}):
            model = data["models"][model]
            if not isinstance(model, str) or not model.strip():
                raise KisoError("Model aliases must be nonempty strings")
        if choice is not None and not isinstance(choice, str):
            raise KisoError("Backend must be a profile name or backend name")
        if model and not literal:
            prefix, sep, rest = model.partition(":")
            if sep and (prefix in profiles or prefix in BACKENDS or prefix in ALIASES):
                if backend and ALIASES.get(prefix, prefix) != ALIASES.get(backend, backend):
                    raise KisoError(f"Conflicting backend {backend!r} and model prefix {prefix!r}")
                choice, model = prefix, rest
            elif model in profiles and not backend:
                choice, model = model, None
        if not choice:
            if model and (
                model == "best" or model.startswith(("claude-", "sonnet", "opus", "haiku", "fable"))
            ):
                choice = "anthropic"
            elif model and model.startswith("gemini-"):
                choice = "gemini"
            elif model and model.startswith(("gpt-", "o1-", "o3-", "o4-")):
                choice = "openai"
            else:
                order = ("anthropic", "openai", "gemini")
                choice = (
                    "anthropic"
                    if self.getenv("ANTHROPIC_AUTH_TOKEN")
                    else next((b for b in order if self.getenv(BACKENDS[b][1])), None)
                )
                # An untrusted checkout must never silently move a local session
                # to a hosted model by shipping an .env file.
                if not choice and self.dotenv and (self.trusted or self.dotenv.explicit):
                    choice = (
                        "anthropic"
                        if self.dotenv.get("ANTHROPIC_AUTH_TOKEN")
                        else next((b for b in order if self.dotenv.get(BACKENDS[b][1])), None)
                    )
                if not choice:
                    saved = self.credentials()
                    choice = next((b for b in order if saved.get(BACKENDS[b][1])), None)
                    if not choice:
                        choice = "anthropic" if data.get("apiKeyHelper") else "ollama"
        opts = profiles.get(choice, {})
        if not isinstance(opts, dict):
            raise KisoError(f"Profile {choice} must be an object")
        if "accountId" in opts and (
            not isinstance(opts["accountId"], str)
            or not re.fullmatch(r"[A-Za-z0-9_.@-]{1,100}", opts["accountId"])
        ):
            raise KisoError("Use a short non-secret accountId in the model profile")
        kind = opts.get("backend", choice)
        if not isinstance(kind, str):
            raise KisoError("Invalid profile backend")
        kind = ALIASES.get(kind, kind)
        if kind not in BACKENDS:
            raise KisoError(
                f"Unknown backend/profile {kind!r}. Available: " + ", ".join([*BACKENDS, *profiles])
            )
        default_base, default_key, default_model, prefix = BACKENDS[kind]
        name = model or opts.get("model") or self.getenv(prefix + "_MODEL")
        if not name and kind == "anthropic":
            name = self.getenv("ANTHROPIC_DEFAULT_MODEL")
        name = name or default_model
        plan_model = opts.get("planModel")
        if plan_model is not None and (not isinstance(plan_model, str) or not plan_model.strip()):
            raise KisoError("planModel must be a model ID or profile name")
        if not literal and kind == "anthropic" and isinstance(name, str):
            if name == "default":
                name = opts.get("model") or self.getenv("ANTHROPIC_DEFAULT_MODEL") or default_model
                if name == "default":
                    name = default_model
            if name == "best":
                name = "opus"
            if name == "opusplan":
                name, plan_model = "sonnet", "opus"
            if name in MODEL_ALIASES:
                name = self.getenv(*MODEL_ALIASES[name])
        if (
            not isinstance(name, str)
            or not name.strip()
            or name.strip() != name
            or any(ord(c) < 32 for c in name)
        ):
            raise KisoError("Invalid model name")
        rules = ModelPolicy(data, kind, opts)
        if not literal and (kind in CLAUDE_APIS or "modelOverrides" in opts):
            name = rules.overrides.get(name, name)
        if not for_discovery and kind not in ("demo", "script"):
            rules.require(name)
        url = (
            base_url
            or opts.get("baseUrl")
            or self.getenv(prefix + "_BASE_URL")
            or (self.getenv("OLLAMA_HOST") if kind == "ollama" else None)
            or default_base
        )
        if not isinstance(url, str):
            raise KisoError("baseUrl must be a URL string")
        if kind in ("bedrock", "vertex", "foundry"):
            url, default_base = _cloud_urls(kind, opts, url, self.getenv)
        if (
            kind in ("anthropic", "foundry")
            and "apiKeyEnv" not in opts
            and "apiKeyHelper" not in opts
            and key_env is None
            and (
                self.getenv(prefix + "_AUTH_TOKEN")
                or (not self.getenv(default_key) and self.secret(prefix + "_AUTH_TOKEN"))
            )
        ):
            default_key = prefix + "_AUTH_TOKEN"
            opts = {**opts, "bearer": True}
        if kind == "ollama" and "://" not in url:
            url = "http://" + url
        if url:
            validate_endpoint(url, allow_http=bool(opts.get("allowInsecureHttp")))
        self.require_endpoint(kind, url)

        # A CLI URL or custom profile does not implicitly inherit the vendor's
        # production credential. A paired *_BASE_URL and *_API_KEY in the caller's
        # environment remains the conventional opt-in for compatibility servers.
        def origin(address):
            parsed = urlsplit(address)
            return (parsed.scheme, parsed.netloc)

        profile_url = (
            opts.get("baseUrl")
            or self.getenv(prefix + "_BASE_URL")
            or (self.getenv("OLLAMA_HOST") if kind == "ollama" else None)
            or default_base
        )
        override = bool(base_url and origin(url) != origin(profile_url))
        if origin(url) != origin(default_base) and (
            base_url or opts.get("baseUrl") or not self.getenv(default_key)
        ):
            default_key = ""
        key_name = (
            key_env
            if key_env is not None
            else ""
            if override
            else opts.get("apiKeyEnv", default_key)
        )
        if not isinstance(key_name, str) or (
            key_name and not re.fullmatch(r"[A-Za-z_]\w*", key_name)
        ):
            raise KisoError("apiKeyEnv must be an environment variable name or an empty string")
        key = self.api_key(key_name)
        if kind in {"anthropic", "foundry"} and key_name == prefix + "_AUTH_TOKEN":
            opts = {"bearer": True, **opts}
        if key_name:
            self.secret_vars.add(key_name)
        helper = None
        if key_env is None and not override and kind not in {"demo", "script"}:
            command = opts.get("apiKeyHelper")
            top_level = kind == "anthropic" and choice not in profiles and not key and not command
            if top_level:
                command = data.get("apiKeyHelper")
            if command is not None:
                if "apiKeyEnv" in opts:
                    raise KisoError("Choose apiKeyHelper or apiKeyEnv in this profile")
                pinned = (opts.get("baseUrl") or default_base).rstrip("/")
                if not pinned or pinned != url.rstrip("/"):
                    raise KisoError("Pin the apiKeyHelper endpoint with baseUrl in a named profile")
                from .key_helper import configured

                ttl = (data if top_level else opts).get(
                    "apiKeyHelperTtlMs", self.getenv("CLAUDE_CODE_API_KEY_HELPER_TTL_MS", "300000")
                )
                name_for_binding = choice if choice in profiles else ""
                helper = configured(self, command, (name_for_binding, kind, pinned), ttl)
                key_name = key = ""
                if top_level:
                    opts = {**opts, "dualAuth": True}
        aws_region, aws_credentials = "", None
        if kind == "bedrock" and key_env is None and not override:
            explicit_signing = opts.get("awsSigV4") is True or "awsCredentialExport" in opts
            if explicit_signing and ("apiKeyEnv" in opts or helper):
                raise KisoError("Choose a Bedrock token or SigV4 authentication")
            if not helper and "apiKeyEnv" not in opts and (not key or explicit_signing):
                from .aws_auth import prepare

                aws_region, aws_credentials, helper = prepare(
                    self, opts, choice if choice in profiles else "", url.rstrip("/"), default_base
                )
                if aws_region:
                    key_name = key = ""
        headers = {}
        refs = {} if override else opts.get("headerEnv", {})
        if not isinstance(refs, dict):
            raise KisoError("headerEnv must map headers to environment variable names")
        for header, env in refs.items():
            if (
                not isinstance(header, str)
                or not re.fullmatch(r"[A-Za-z0-9_-]+", header)
                or header.lower() in {"host", "content-length", "transfer-encoding"}
                or not isinstance(env, str)
                or not re.fullmatch(r"[A-Za-z_]\w*", env)
            ):
                raise KisoError("Invalid headerEnv mapping")
            value = self.secret(env)
            if value is None:
                raise KisoError(f"Missing header environment variable: {env}")
            headers[header] = value
            self.secret_vars.add(env)
        price = prices if prices is not None else opts.get("prices", data.get("prices"))
        if isinstance(price, dict):
            price = price.get(name)
        if kind in {"demo", "script"}:
            price = [0, 0]
        if price is not None:
            if not isinstance(price, list) or len(price) not in {2, 4}:
                raise KisoError(
                    "prices requires [input,output] or [input,output,cache_read,cache_write]"
                )
            price = [number(v, "price") for v in price]
        return Route(
            backend=kind,
            model=name,
            base=url.rstrip("/"),
            key_env=key_name,
            key=key,
            headers=headers,
            stream=bool(opts.get("stream", True) if stream is None else stream),
            timeout=number(
                timeout if timeout is not None else opts.get("timeout", 120),
                "timeout",
                minimum=0.01,
                maximum=86400,
            ),
            retries=number(
                retries if retries is not None else opts.get("retries", 2),
                "retries",
                integer=True,
                maximum=10,
            ),
            max_tokens=number(
                max_tokens if max_tokens is not None else opts.get("maxTokens", 8192),
                "maxTokens",
                minimum=1,
                integer=True,
            ),
            window=number(
                opts.get("contextWindow", 128000), "contextWindow", minimum=1024, integer=True
            ),
            prices=price,
            label=choice if choice in profiles else "",
            options=opts,
            key_helper=helper,
            aws_region=aws_region,
            aws_credentials=aws_credentials,
            plan_model=plan_model,
        )

    def save_user(self, changes: dict):
        from .util import save_json

        path = secure_dir(self.home) / "settings.json"
        before = load_json(path) if path.exists() else {}
        save_json(path, deep_merge(before, changes))


def check_account(meta, route, allow=False):
    """An optional operator-supplied account label, never a fingerprint of a secret."""
    if not meta or allow or not meta.get("route"):
        return
    if meta["route"].partition(":")[0] == (route.label or route.backend) and meta.get(
        "account_id"
    ) != route.options.get("accountId"):
        raise KisoError(
            "This profile's accountId changed. Verify the destination and resume with "
            "--allow-account-switch if it should receive this conversation."
        )
