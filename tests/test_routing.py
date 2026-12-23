"""Regression tests for switching endpoints, profiles and models without losing history."""

import os
from unittest.mock import patch

from kiso import Agent, Call, Config, Message, Policy, Route
from kiso.cli import make_options, make_route, open_agent, parser
from kiso.jobs import child_env
from kiso.providers import Script, create
from kiso.types import Request
from kiso.util import Denied, KisoError, dumps, save_json
from tests.test_core import Fixture
from tests.test_providers import EVENTS


class Routing(Fixture):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, {"PATH": os.defpath}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.config.data = {
            "profiles": {
                "local": {
                    "backend": "openai",
                    "model": "qwen3:8b",
                    "baseUrl": "http://localhost:8080/v1",
                    "prices": {"qwen3:8b": [1, 2], "fast": [0, 0]},
                    "toolFormat": "qwen",
                }
            }
        }

    def ns(self, *args):
        return parser().parse_args(list(args))

    def test_local_models_only_blocks_foreign_routes_and_helpers(self):
        from kiso.providers.discovery import inventory

        self.config.data["profiles"] = {
            "lan": {"backend": "openai", "baseUrl": "https://192.168.1.99/v1"},
            "local": {"backend": "openai", "baseUrl": "http://127.0.0.1:8080/v1"},
            "public": {"backend": "anthropic", "apiKeyHelper": ["/unused"]},
        }
        self.config.data["models"] = {"a": "local:tiny", "b": "public:cloud"}
        cfg = Config.load(
            self.root, home=self.home, local_models_only=True, settings=self.config.data
        )
        os.environ["OPENAI_API_KEY"] = "unused"
        self.assertEqual(cfg.route().backend, "ollama")
        self.assertEqual(cfg.route("gpt-oss:20b").backend, "ollama")
        self.assertEqual(cfg.route("a").name, "local:tiny")
        self.assertFalse(cfg.route("a").key)
        self.assertEqual(cfg.selectable(), ["local"])
        self.assertEqual(cfg.selectable("models"), ["a"])
        self.assertEqual(cfg.route("openai:a", base_url="http://[::1]:8000/v1").model, "a")
        with (
            patch("kiso.key_helper.configured", side_effect=AssertionError("helper used")),
            patch("kiso.providers.discovery.urlopen", side_effect=AssertionError("network")),
        ):
            for name in ("lan", "b", "public", "openai:o1", "gemini:example"):
                with self.subTest(name=name), self.assertRaises(Denied):
                    cfg.route(name, for_discovery=True)
            with self.assertRaises(Denied):
                inventory(cfg, self.config.route(backend="openai"), "list")

    def test_local_models_only_exact_authority_and_user_control(self):
        from kiso.config import loopback_url

        for url in (
            "http://localhost:1234/v1",
            "https://127.0.0.1.example.org",
            "https://127.0.0.1@example.org",
            "https://[::1]example.org",
            "https://[::1]:65536",
            "https://[::1]:0",
            "file://127.0.0.1/path",
            "https://0.0.0.0",
            "https://::1",
            "http://127.0.0.2",
        ):
            self.assertFalse(loopback_url(url), url)
        save_json(self.home / "settings.json", {"localModelsOnly": True})
        save_json(self.root / ".kiso/settings.json", {"localModelsOnly": False})
        cfg = Config.load(self.root, home=self.home, trust=True)
        self.assertTrue(cfg.local_models_only)
        with self.assertRaises(Denied):
            cfg.route("openai:gpt")
        with self.assertRaisesRegex(KisoError, "boolean"):
            Config.load(self.root, home=self.home, settings={"localModelsOnly": "yes"})
        cfg = Config.load(
            self.root, home=self.home, settings={"localModelsOnly": False}, local_models_only=True
        )
        self.assertTrue(cfg.local_models_only)
        self.assertTrue(loopback_url("https://[::1]/v1"))

    def test_local_models_only_maintained_across_all_transitions(self):
        cfg = Config.load(self.root, home=self.home, local_models_only=True)
        invalid = self.config.route("openai:cloud")
        primary = cfg.route("demo:one")
        with Agent(cfg, store=self.db, route=primary) as a:
            with self.assertRaises(Denied):
                a.switch_model("openai:cloud")
            with self.assertRaises(Denied):
                a.switch_provider(invalid, Script(["not used"]))
            a.options.plan_model = invalid
            with self.assertRaises(Denied):
                a.change_mode("plan")
            self.assertEqual(a.policy.mode, "default")
            self.assertIs(a.engine.route, primary)
            a.options.fallbacks = ["openai:cloud"]
            self.assertTrue(a.query("stay here").is_error)
            a.options.fallbacks = []
            self.assertFalse(a.query("now").is_error)
        with self.assertRaises(Denied):
            cfg.restored_route(invalid.metadata())

    def test_preserve_token_auth_after_explicit_reselection(self):
        for kind, prefix in [("anthropic", "ANTHROPIC"), ("foundry", "ANTHROPIC_FOUNDRY")]:
            token = prefix + "_AUTH_TOKEN"
            self.config.environment = {token: "unit", "ANTHROPIC_FOUNDRY_RESOURCE": "example"}
            original = self.config.route(backend=kind)
            selected = self.config.route(
                backend=kind, key_env=original.key_env, base_url=original.base
            )
            for route in (original, selected):
                headers = create(route).auth()
                self.assertEqual(headers.get("Authorization"), "Bearer unit")
                self.assertNotIn("x-api-key", headers)

    def test_explicit_precedence(self):
        os.environ.update(KISO_MODEL="anthropic:remote", KISO_BACKEND="openai")
        for args, backend in (
            (["--script", "test.json"], "script"),
            (["--demo"], "demo"),
            (["--backend", "ollama"], "ollama"),
        ):
            self.assertEqual(make_route(self.config, self.ns(*args)).backend, backend)
        with self.assertRaises(KisoError):
            make_route(self.config, self.ns("--demo", "--model", "openai:gpt-4.1"))
        self.assertEqual(self.config.route("local").model, "qwen3:8b")
        with self.assertRaises(KisoError):
            self.config.route(max_tokens=0)

    def test_credential_isolation(self):
        os.environ.update(OPENAI_API_KEY="production", HDR="private", CLIENTID="value")
        c = self.config
        self.assertEqual(c.route(backend="openai").key, "production")
        self.assertEqual(c.route(backend="local").key, "")
        self.assertEqual(c.route(backend="openai", base_url="http://localhost:8000/v1").key, "")
        c.data["profiles"]["local"].update(headerEnv={"X-ID": "HDR"}, apiKeyEnv="CLIENTID")
        self.assertNotIn("HDR", child_env(c))
        r = c.route(backend="local")
        self.assertEqual((r.key, r.headers["X-ID"]), ("value", "private"))
        other = c.route(backend="local", base_url="https://override.example")
        self.assertEqual((other.key, other.headers), ("", {}))
        c.data["profiles"]["public"] = {
            "backend": "openai",
            "apiKeyEnv": "CLIENTID",
            "headerEnv": {"X-ID": "HDR"},
        }
        other = c.route(backend="public", base_url="http://127.0.0.1:1234/v1")
        self.assertEqual((other.key, other.headers), ("", {}))
        self.assertNotIn("CLIENTID", child_env(c))
        local = c.route(backend="openai", base_url="http://localhost:8000/v1", key_env="CLIENTID")
        self.assertEqual(local.key, "value")
        self.assertNotIn("value", dumps(local.metadata()))
        self.assertNotIn("value", repr(local))

    def test_implicit_local_credentials(self):
        save_json(self.home / "credentials.json", {"GEMINI_API_KEY": "saved"})
        self.assertEqual(self.config.route().backend, "gemini")
        self.assertEqual(self.config.route().key, "saved")
        os.environ["OPENAI_API_KEY"] = "environment"
        self.assertEqual(self.config.route().backend, "openai")
        self.config.bare = True
        self.assertFalse(self.config.route(backend="gemini").key)

    def test_switch_model_keeps_endpoint(self):
        c = self.config
        r = c.route(backend="openai", base_url="http://127.0.0.1:9999/custom/v1", key_env="CUSTOM")
        ns = self.ns("--fallback-model", "new-model")
        opts = make_options(c, ns)
        with Agent(c, store=self.db, route=r, options=opts) as agent:
            r2 = agent.switch_model("different")
            self.assertEqual((r2.base, r2.key_env), (r.base, r.key_env))
            backup = c.related_route(r2, opts.fallbacks[0])
            self.assertEqual((backup.base, backup.key_env), (r.base, r.key_env))
            self.assertEqual(agent.switch_model("local").prices, [1, 2])
            self.assertEqual(agent.switch_model("fast").prices, [0, 0])
            self.assertEqual(agent.switch_model("ollama:granite:8b").model, "granite:8b")

    def test_literal_id_never_changes_provider_or_resolves_an_alias(self):
        c = self.config
        c.data["models"] = {"nearby": "gemini:elsewhere"}
        local = c.route(backend="local")
        with Agent(c, store=self.db, route=local) as agent:
            for model in ("nearby", "anthropic:opus", "test:latest", "local"):
                exact = agent.switch_model(model, literal=True)
                self.assertEqual(exact.name, "local:" + model)
                self.assertEqual(exact.base, local.base)
                self.assertEqual(exact.backend, "openai")
                meta = self.db.info(agent.sid)["meta"]
                self.assertEqual(c.restored_route(meta).model, model)
                self.assertEqual(make_route(c, self.ns(), meta).model, model)
                args = self.ns("--backend", "local", "--model", model, "--literal-model")
                self.assertEqual(make_route(c, args).name, exact.name)
            self.assertEqual(agent.switch_model("nearby").backend, "gemini")
        with self.assertRaises(KisoError):
            make_route(c, self.ns("--literal-model"))
        with self.assertRaises(KisoError):
            make_route(c, self.ns("--literal-model", "--model", "nearby"))

    def test_failed_route_save_keeps_current_provider(self):
        c = self.config
        local = c.route(backend="local")
        with Agent(c, store=self.db, route=local) as agent:
            provider = agent.engine.provider
            with (
                patch.object(self.db, "update", side_effect=OSError("full disk")),
                self.assertRaises(OSError),
            ):
                agent.switch_model("new")
            self.assertIs(agent.engine.provider, provider)
            self.assertIs(agent.engine.route, local)

    def test_implicit_resume_cli_and_web(self):
        c = self.config
        saved = c.route(backend="local").metadata()
        self.db.update(self.sid, **saved)
        self.db.append(self.sid, Message("user", "first"))
        self.db.new(self.root, "status command")
        ns = self.ns("--continue", "--model", "fast", "--no-stream")
        with open_agent(c, ns, make_options(c, ns)) as a:
            self.assertEqual(a.sid, self.sid)
            self.assertEqual(a.engine.route.name, "local:fast")
            self.assertEqual(a.engine.route.options["toolFormat"], "qwen")
            self.assertFalse(a.engine.route.stream)
        c.data["profiles"]["local"]["baseUrl"] = "https://changed.example/v1"
        with self.assertRaisesRegex(KisoError, "endpoint"), open_agent(c, ns, make_options(c, ns)):
            self.fail("resumed with a changed endpoint")
        ns = self.ns("--continue", "--backend", "demo", "--tools", "")
        with open_agent(c, ns, make_options(c, ns)) as a:
            self.assertEqual(a.engine.route.backend, "demo")
            self.assertIn("follow", a.query("follow").result)
            self.assertEqual(a.store.history(a.sid)[0].text, "first")

    def test_native_signatures_bound_to_endpoint(self):
        route = Route("gemini", "m", "https://first.example")
        p = create(route)
        reply = p.decode(EVENTS["gemini"], lambda t: None)
        req = Request(
            "test",
            [
                Message("user", "call"),
                reply.message(),
                Message("tool", "result", call_id="abc", name="Read"),
            ],
        )
        self.assertIn("signed", dumps(p.payload(req)))
        other = create(route.change(base="https://other.example"))
        new = dumps(other.payload(req))
        self.assertNotIn("signed", new)
        self.assertIn("result", new)
        self.assertIn("Read", new)

    def test_plan_must_be_approved(self):
        p = Policy(self.config, mode="plan", allow=["*"])
        self.assertEqual(p.decision("ExitPlanMode", {}).action, "ask")
        with Agent(self.config, store=self.db, policy=p, provider=Script(["ok"])) as a:
            r = a.runner.call(Call("ExitPlanMode", {"plan": "proceed"}))
            self.assertTrue(r.error)
            self.assertEqual(p.mode, "plan")

    def test_no_automatic_slash_or_attachment(self):
        path = self.root / ".claude/commands"
        path.mkdir(parents=True)
        (path / "test.md").write_text("---\ndisable-model-invocation: true\n---\nsecret command")
        (self.root / "file").write_text("secret contents")
        p = Script(["ok", "ok"])
        with Agent(self.config, provider=p, store=self.db) as a:
            self.assertFalse(a.query("/test @file", manual=False).is_error)
            self.assertEqual(p.requests[-1].messages[-1].text, "/test @file")
            self.assertFalse(a.query("/test", manual=True).is_error)
            self.assertIn("secret command", p.requests[-1].messages[-1].text)

    def test_config_permissions_are_isolated(self):
        (self.root / "CLAUDE.md").write_text("@" + str(self.home / "private.md"))
        (self.home / "private.md").write_text("DO NOT LEAK")
        c = Config.load(
            self.root,
            home=self.home,
            restricted=True,
            trust=True,
            settings={
                "codeMode": True,
                "hooks": {"SessionStart": [{"command": "exit 2"}]},
                "mcpServers": {"test": {"command": "missing"}},
            },
        )
        with Agent(c, store=self.db, provider=Script(["ok"])) as a:
            a.start()
            self.assertNotIn("DO NOT LEAK", a.system_prompt())
            self.assertFalse(a.mcp.servers)
            self.assertFalse(a.hooks.base)
            self.assertFalse(a.policy.visible("Bash"))
            self.assertFalse(a.policy.visible("REPL"))

    def test_dict_deny_not_truthy(self):
        with Agent(
            self.config,
            store=self.db,
            provider=Script(["ok"]),
            approve=lambda *a: {"behavior": "deny"},
        ) as a:
            a.on("PreModelSwitch", lambda _: {"decision": "ask"})
            with self.assertRaises(Denied):
                a.switch_model("demo:demo")
