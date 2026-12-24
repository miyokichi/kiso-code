import os
from unittest.mock import patch

from kiso import Agent, Call, Config, Options, Policy, Route
from kiso.model_policy import ModelPolicy
from kiso.providers import Script
from kiso.providers.discovery import inventory
from kiso.util import Denied, KisoError, save_json
from tests.test_core import Fixture


class ModelSelection(Fixture):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, {"PATH": os.defpath}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def config_for(self, **settings):
        return Config.load(self.root, home=self.home, settings=settings)

    def test_versions_families_and_denials(self):
        policy = ModelPolicy(
            {
                "availableModels": ["sonnet", "claude-sonnet-4-5", "opus", "qwen3:8b", "gpt-4.1"],
                "deniedModels": ["claude-opus-5-5", "gpt-4.1-mini"],
            }
        )
        for allowed in [
            "claude-sonnet-4-5-20250929",
            "claude-sonnet-4-5@20250929",
            "claude-opus-5-6",
            "qwen3:8b",
            "gpt-4.1-nano",
        ]:
            self.assertIsNone(policy.blocked_by(allowed), allowed)
        for denied in [
            "claude-opus-5.5",
            "claude-opus-5-5-20260201[1m]",
            "us.anthropic.claude-opus-5-5-v1:0",
            "gpt-4.1-mini",
        ]:
            self.assertEqual(policy.blocked_by(denied), "deniedModels", denied)
        for missing in [
            "claude-sonnet-4-6",
            "claude-haiku-4-5",
            "gpt-4.10",
            "qwen3:4b",
            "public/claude-opus-5-6",
        ]:
            self.assertEqual(policy.blocked_by(missing), "availableModels", missing)

    def test_prefix_exact_legacy_and_minor_zero(self):
        allowed = ["claude-opus-5", "claude-3-5-sonnet-20241022", "gpt-4"]
        exact = ModelPolicy({"availableModels": allowed, "availableModelsMatch": "exact"})
        prefix = ModelPolicy({"availableModels": allowed})
        self.assertTrue(exact.blocked_by("claude-opus-5-1"))
        self.assertTrue(exact.blocked_by("gpt-4.1"))
        self.assertFalse(prefix.blocked_by("claude-opus-5-1"))
        self.assertFalse(prefix.blocked_by("gpt-4.1"))
        self.assertFalse(exact.blocked_by("claude-opus-5-20260101"))
        self.assertFalse(exact.blocked_by("anthropic.claude-3-5-sonnet-20241022-v2:0"))
        self.assertTrue(exact.blocked_by("claude-3-5-sonnet-20240620"))
        denied = ModelPolicy({"deniedModels": ["claude-opus-5-0", "claude-sonnet-5"]})
        self.assertTrue(denied.blocked_by("claude-opus-5"))
        self.assertFalse(denied.blocked_by("claude-opus-5-1"))
        self.assertTrue(denied.blocked_by("claude-sonnet-5-1"))

    def test_alias_env_catalog_and_server_bound_overrides(self):
        cfg = self.config_for(
            availableModels=["sonnet", "qwen3:8b"],
            models={"work": "local:qwen3:8b", "excluded": "anthropic:opus"},
            profiles={
                "local": {"backend": "ollama", "model": "qwen3:8b"},
                "remote": {"backend": "openai", "model": "gpt-5"},
            },
            modelOverrides={"claude-sonnet-4-6": "office"},
        )
        cfg.environment = {
            "ANTHROPIC_DEFAULT_MODEL": "sonnet",
            "ANTHROPIC_DEFAULT_SONNET_MODEL": "claude-sonnet-4-6",
        }
        route = cfg.route(backend="anthropic")
        self.assertEqual(route.model, "office")
        self.assertEqual(cfg.restored_route(route.metadata()).model, "office")
        self.assertEqual(
            cfg.route("claude-sonnet-4-6", backend="openai").model, "claude-sonnet-4-6"
        )
        self.assertEqual(
            cfg.route("claude-sonnet-4-6", backend="anthropic", literal=True).model,
            "claude-sonnet-4-6",
        )
        cfg.environment["ANTHROPIC_DEFAULT_SONNET_MODEL"] = "claude-opus-5-5"
        with self.assertRaises(Denied):
            cfg.route("sonnet")
        self.assertEqual(cfg.selectable(), ["local"])
        self.assertEqual(cfg.selectable("models"), ["work"])
        listing = {
            "active": "local:qwen3:8b",
            "models": [{"id": "qwen3:8b"}, {"id": "qwen3:4b"}],
            "truncated": False,
        }
        with patch("kiso.providers.discovery.list_models", return_value=listing):
            self.assertEqual(
                inventory(cfg, cfg.route("work"), "list")["models"], [{"id": "qwen3:8b"}]
            )

    def test_profiles_can_only_narrow_access(self):
        cfg = self.config_for(
            availableModels=["sonnet", "haiku"],
            profiles={
                "gateway": {
                    "backend": "openai",
                    "model": "claude-sonnet-4-6",
                    "availableModels": ["sonnet", "opus"],
                    "modelOverrides": {
                        "claude-sonnet-4-6": "my-server",
                        "claude-opus-5-6": "opaque",
                    },
                }
            },
        )
        route = cfg.route("gateway")
        self.assertEqual(route.model, "my-server")
        for model in ("opaque", "claude-opus-5-6", "claude-haiku-4-5"):
            with self.assertRaisesRegex(Denied, "availableModels"):
                cfg.related_route(route, model)
        cfg.data["deniedModels"] = ["sonnet"]
        with self.assertRaisesRegex(Denied, "deniedModels"):
            cfg.restored_route(route.metadata())
        with self.assertRaisesRegex(Denied, "deniedModels"):
            cfg.related_route(route, "my-server", literal=True)

    def test_cannot_reenable_by_project_or_explicit_route(self):
        save_json(self.home / "settings.json", {"availableModels": []})
        save_json(
            self.root / ".claude/settings.json",
            {"availableModels": ["gpt-5"], "modelOverrides": {"claude-opus-5": "gpt-5"}},
        )
        cfg = Config.load(self.root, home=self.home, trust=True)
        self.assertNotIn("modelOverrides", cfg.data)
        with self.assertRaises(Denied):
            cfg.route("gpt-5")
        route = cfg.route("gpt-5", for_discovery=True)
        with self.assertRaises(Denied):
            Agent(cfg, route=route, store=self.db)
        with Agent(cfg, store=self.db, route=cfg.route(backend="demo")) as a:
            with self.assertRaises(Denied):
                a.switch_provider(Route("openai", "gpt-5"))
            self.assertEqual(a.engine.route.backend, "demo")

    def test_fallback_subagent_and_advisor(self):
        cfg = self.config_for(deniedModels=["excluded"])
        route = cfg.route("openai:ok")
        opts = Options(fallbacks=[Route("openai", "excluded")], advisor="excluded")
        with (
            Agent(
                cfg,
                route=route,
                store=self.db,
                options=opts,
                policy=Policy(cfg, allow=["Advisor"]),
                provider=Script([{"error": "busy", "transient": True}]),
            ) as a,
            patch("kiso.engine.create", side_effect=AssertionError("no fallback request")),
        ):
            res = a.query("run")
            self.assertTrue(res.is_error)
            self.assertIn("deniedModels", res.result)
            for call in (
                Call("Agent", {"prompt": "check", "model": "excluded"}),
                Call("Advisor", {"question": "check"}),
            ):
                out = a.runner.call(call)
                self.assertTrue(out.error)
                self.assertIn("deniedModels", out.text)

    def test_invalid_policy(self):
        for options in (
            {"availableModels": None},
            {"availableModels": [None]},
            {"deniedModels": "opus"},
            {"availableModelsMatch": "contains"},
            {"enforceAvailableModels": "false"},
            {"modelOverrides": {"alias": "invalid"}},
            {"modelOverrides": {"claude-opus-5": 5}},
            {"modelOverrides": {"claude-opus-5": "dup", "claude-sonnet-4-6": "dup"}},
        ):
            with self.subTest(options=options), self.assertRaises(KisoError):
                self.config_for(**options).route(backend="anthropic")

    def test_default_and_named_aliases(self):
        self.assertEqual(self.config.route("best").model, self.config.route("opus").model)
        self.assertEqual(self.config.route("fable").model, "claude-fable-5-2")
        self.assertEqual(
            self.config.route("default", backend="anthropic").model, "claude-sonnet-4-6"
        )
        self.assertEqual(self.config.route("best", backend="ollama").model, "best")

    def test_plan_transition_and_approval_restore_exact_adapter(self):
        primary = Script([{"calls": [{"name": "EnterPlanMode"}]}, "implementation done"])
        plan = Script(
            [{"calls": [{"name": "ExitPlanMode", "arguments": {"plan": "change one line"}}]}]
        )
        options = Options(
            plan_model="responses:planner", plan_instructions="Only propose one line."
        )
        trace = []
        approvals = []
        with (
            Agent(
                self.config,
                route=Route("ollama", "editor"),
                store=self.db,
                provider=primary,
                options=options,
                policy=Policy(self.config, mode="acceptEdits"),
                approve=lambda name, *args: approvals.append(name) or True,
                emit=trace.append,
            ) as a,
            patch("kiso.engine.create", return_value=plan) as factory,
        ):
            result = a.query("plan then implement")
            self.assertFalse(result.is_error, result.result)
            self.assertEqual(result.result, "implementation done")
            self.assertEqual(approvals, ["ShareHistory", "ExitPlanMode"])
            self.assertEqual(a.policy.mode, "acceptEdits")
            self.assertIs(a.engine.provider, primary)
            self.assertTrue(a.engine.custom)
            factory.assert_called_once()
            self.assertEqual(len(plan.requests), 1)
            self.assertIn("Only propose one line.", plan.requests[0].system)
            self.assertNotIn("Edit", [t.name for t in plan.requests[0].tools])
            self.assertIn("Edit", [t.name for t in primary.requests[-1].tools])
            self.assertNotIn("Only propose one line.", primary.requests[-1].system)
            self.assertIn("Plan approved", primary.requests[-1].messages[-1].text)
            self.assertEqual(
                [e["phase"] for e in trace if e.get("subtype") == "model_switch"],
                ["plan", "execute"],
            )
            self.assertEqual(self.db.info(a.sid)["meta"]["route"], "ollama:editor")

    def test_denied_plan_approval_keeps_read_only_session(self):
        planner = Script(
            [{"calls": [{"name": "ExitPlanMode", "arguments": {"plan": "implement"}}]}, "waiting"]
        )
        primary = Script(["ready"])
        with (
            Agent(
                self.config,
                route=Route("openai", "editor"),
                provider=primary,
                store=self.db,
                options=Options(plan_model="ollama:planner"),
                policy=Policy(self.config, mode="plan"),
                approve=lambda *args: False,
            ) as a,
            patch("kiso.engine.create", return_value=planner),
        ):
            result = a.query("how?")
            self.assertEqual(result.result, "waiting")
            self.assertEqual(a.policy.mode, "plan")
            self.assertEqual(a.engine.route.name, "ollama:planner")
            self.assertEqual(a.engine.context()["model"], "ollama:planner")
            self.assertEqual(primary.requests, [])
            self.assertEqual(self.db.info(a.sid)["meta"]["route"], "openai:editor")
            self.assertNotIn("Write", a.runner.available())
            a.change_mode("default")
            self.assertEqual(a.query("continue").result, "ready")
            self.assertIs(a.engine.provider, primary)

    def test_model_hook_veto_keeps_mode_and_provider(self):
        primary = Script([])
        with Agent(
            self.config,
            route=Route("openai", "editor"),
            provider=primary,
            store=self.db,
            options=Options(plan_model="demo:planner"),
        ) as a:
            blocked = {"demo:planner"}
            a.on(
                "PreModelSwitch",
                lambda e: (
                    {"decision": "block", "reason": "blocked by hook"}
                    if e["to_model"] in blocked
                    else {}
                ),
            )
            with self.assertRaisesRegex(Denied, "blocked by hook"):
                a.change_mode("plan")
            self.assertIs(a.engine.provider, primary)
            self.assertEqual(a.policy.mode, "default")
            blocked.clear()
            a.change_mode("plan")
            blocked.add("openai:editor")
            with self.assertRaisesRegex(Denied, "blocked by hook"):
                a.change_mode("acceptEdits")
            self.assertEqual(a.policy.mode, "plan")
            self.assertEqual(a.engine.route.name, "demo:planner")
            blocked.clear()
            a.change_mode("default")
            self.assertIs(a.engine.provider, primary)

    def test_callback_failure_rolls_back_both_sides_of_planning(self):
        original = Script(["answer"])
        with Agent(
            self.config,
            route=Route("openai", "editor"),
            provider=original,
            store=self.db,
            options=Options(plan_model="demo:planner"),
        ) as a:
            fail = True

            def observer(event):
                if fail:
                    raise RuntimeError("observer failed")

            a.on("PostModelSwitch", observer)
            with self.assertRaisesRegex(RuntimeError, "observer failed"):
                a.change_mode("plan")
            self.assertIs(a.engine.provider, original)
            self.assertTrue(a.engine.custom)
            self.assertEqual(a.policy.mode, "default")
            fail = False
            a.change_mode("plan")
            planner = a.engine.provider
            fail = True
            with self.assertRaisesRegex(RuntimeError, "observer failed"):
                a.change_mode("dontAsk")
            self.assertEqual(a.policy.mode, "plan")
            self.assertEqual(a.engine.route.name, "demo:planner")
            self.assertEqual(a.engine.primary.name, "openai:editor")
            self.assertIs(a.engine.provider, planner)
            self.assertFalse(a.engine.custom)
            fail = False
            a.change_mode("default")
            self.assertIs(a.engine.provider, original)
            self.assertEqual(a.query("Continue").result, "answer")

    def test_manual_switch_failure_preserves_the_persisted_profile(self):
        original = Script(["answer"])
        with Agent(self.config, route=Route("demo", "old"), provider=original, store=self.db) as a:
            a.query("hello")

            def fail(_):
                raise RuntimeError("callback failed")

            a.on("PostModelSwitch", fail)
            with self.assertRaisesRegex(RuntimeError, "callback failed"):
                a.switch_model("demo:other")
            self.assertEqual(a.engine.route.name, "demo:old")
            self.assertIs(a.engine.provider, original)
            self.assertEqual(a.store.info(a.sid)["meta"]["route"], "demo:old")

    def test_opusplan_alias_and_profile_mode(self):
        self.config.environment = {
            "ANTHROPIC_DEFAULT_OPUS_MODEL": "plan-big",
            "ANTHROPIC_DEFAULT_SONNET_MODEL": "dev-small",
        }
        route = self.config.route("opusplan", base_url="http://localhost:9911")
        self.assertEqual(route.model, "dev-small")
        with Agent(self.config, route=route, store=self.db) as a:
            a.change_mode("plan")
            self.assertEqual(a.engine.route.name, "anthropic:plan-big")
            self.assertEqual(a.engine.route.base, "http://localhost:9911")
            a.change_mode("default")
            self.assertIs(a.engine.route, route)
        cfg = self.config_for(
            profiles={
                "lab": {"backend": "ollama", "model": "local", "planModel": "openai:restricted"}
            },
            deniedModels=["restricted"],
        )
        with Agent(cfg, route=cfg.route("lab"), store=self.db) as a:
            with self.assertRaisesRegex(Denied, "deniedModels"):
                a.change_mode("plan")
            self.assertEqual(a.policy.mode, "default")
            self.assertEqual(a.engine.route.name, "lab:local")
