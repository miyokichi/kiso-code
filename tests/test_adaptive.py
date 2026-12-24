from unittest.mock import patch

from kiso import Agent, Options
from kiso.config import Route
from kiso.engine import LimitError, Meter
from kiso.providers import Script, create
from kiso.routing import classify
from kiso.tuning import prepare
from kiso.types import Message, Request, Tool
from kiso.util import Denied
from tests.test_core import Fixture


class Adaptive(Fixture):
    def agent(self, **kwargs):
        a = Agent(self.config, route=self.config.route(backend="ollama"), store=self.db, **kwargs)
        self.addCleanup(a.close)
        return a

    def test_classifier(self):
        for name, group in (
            ("研究の進め方を調べて", "research"),
            ("fix a bug", "implementation"),
            ("調査して直して", "implementation"),
            ("PRをレビュー", "review"),
            ("変更をレビューして", "review"),
            ("修正した箇所をレビューして", "review"),
            ("修正箇所を教えて", "research"),
            ("レビュー結果を確認して修正して", "implementation"),
            ("How do I fix this?", "research"),
            ("Review the patch and fix it", "implementation"),
            ("Review these changes", "review"),
            ("/test-gen src/cache.py", "implementation"),
            ("/diagnose 保存できない", "research"),
            ("/pr-draft", "review"),
            ("/a11y 入力欄", "review"),
            ("/explain 変更", "research"),
            ("some task", "default"),
        ):
            self.assertEqual(classify(name), group)

    def test_routing_is_scoped_and_approval_is_per_session(self):
        events = []
        selections = []
        remote = Script(["one", "two"])
        a = self.agent(
            options=Options(routing={"research": "openai:reader"}),
            approve=lambda name, data, ctx: selections.append((name, data["endpoint"])) or True,
            emit=events.append,
        )
        a.engine.provider = Script(["three"])
        with patch("kiso.engine.create", return_value=remote):
            for text in ("調べて", "explain code", "hello"):
                r = a.query(text)
                self.assertFalse(r.is_error, r.result)
        self.assertEqual(selections, [("ShareHistory", "https://api.openai.com/v1")])
        self.assertEqual(
            [e["task"] for e in events if e.get("phase") == "routing"], ["research", "research"]
        )
        self.assertEqual(len(remote.requests), 2)
        self.assertEqual(self.db.info(a.sid)["meta"]["backend"], "ollama")
        self.assertEqual(a.engine.route.backend, "ollama")
        self.assertEqual(r.result, "three")

    def test_headless_refusal_before_automatic_or_manual_transfer(self):
        a = self.agent(options=Options(routing={"research": "openai:reader"}))
        a.engine.provider = Script(["safe"])
        a.query("hello")
        with patch("kiso.engine.create", side_effect=AssertionError("must not create new adapter")):
            r = a.query("explain code")
            self.assertTrue(r.is_error)
            self.assertIn("history-policy", r.result)
            with self.assertRaises(Denied):
                a.switch_model("openai:cloud")
        self.assertEqual(a.engine.route.backend, "ollama")

    def test_fallback_does_not_leak(self):
        a = self.agent(options=Options(fallbacks=["openai:failover"], history_policy="deny"))
        a.engine.provider = Script([{"error": "unavailable", "status": 429, "transient": True}])
        with patch("kiso.engine.create", side_effect=AssertionError("network")):
            r = a.query("question")
        self.assertTrue(r.is_error)
        self.assertIn("history-policy", r.result)

    def test_transfer_protects_pins_even_with_no_messages(self):
        from kiso.continuity import notes

        a = self.agent(options=Options(history_policy="deny"))
        notes(a, "pin", "keep project private")
        with self.assertRaises(Denied):
            a.switch_model("openai:new")

    def test_resumed_history_is_protected_before_the_first_request(self):
        a = self.agent(provider=Script(["ok"]))
        a.query("private discussion")
        target = self.config.route(backend="openai")
        blocked = Script(["must not run"])
        with Agent(
            self.config,
            store=self.db,
            route=target,
            resume=a.sid,
            provider=blocked,
            options=Options(history_policy="deny"),
        ) as b:
            response = b.query("continue")
            self.assertTrue(response.is_error)
            self.assertIn("history-policy", response.result)
            self.assertFalse(blocked.requests)
            self.assertEqual(self.db.info(b.sid)["meta"]["backend"], "ollama")

    def test_same_endpoint_with_new_account_or_credential_requires_consent(self):
        prompts = []
        a = self.agent(approve=lambda name, data, ctx: prompts.append((name, data)) or False)
        route = self.config.route(backend="openai").change(options={"accountId": "first"})
        a.switch_provider(route, Script(["ok"]))
        self.assertFalse(a.query("hello").is_error)
        a.switch_provider(route.change(model="next"), Script(["ok"]))
        self.assertFalse(prompts)
        for new in (
            route.change(options={"accountId": "second"}),
            route.change(key_env="OTHER_API_KEY"),
            route.change(base="https://api.openai.com/another-path"),
        ):
            with self.assertRaises(Denied):
                a.switch_provider(new, Script([]))
        self.assertEqual([name for name, _ in prompts], ["ShareHistory"] * 3)
        self.assertEqual(prompts[0][1]["account"], "second")
        self.assertEqual(a.engine.route.model, "next")

    def test_custom_provider_preserves_unmodified_catalogue(self):
        a = self.agent(provider=Script(["done"]))
        r = a.query("hello")
        self.assertFalse(r.is_error)
        sent = a.engine.provider.requests[0]
        self.assertEqual(sent.system, a.system_prompt())
        self.assertIn("TaskStop", {t.name for t in sent.tools})
        self.assertEqual(a.engine.context()["tuning"], "off")

    def test_reserve_overlapping_calls(self):
        route = Route("openai", "one", prices=[0, 1])
        m = Meter(0.001)
        req = Request("", [], max_tokens=2048)
        with m.reservation(route, req):
            self.assertEqual(req.max_tokens, 1000)
            with self.assertRaises(LimitError), m.reservation(route, Request("", [])):
                self.fail("double spending")
        self.assertEqual(m.reserved, 0)
        with (
            self.assertRaises(LimitError),
            m.reservation(route.change(prices=[5000, 1]), Request("large text", [])),
        ):
            self.fail("prefill exceeds budget")

    def test_request_tuning_is_non_destructive(self):
        tool = Tool(
            "Read",
            "desc" * 100,
            {"type": "object", "properties": {"description": {"type": "string", "title": "text"}}},
        )
        request = Request("start", [Message("user", "hello")], tools=[tool], effort="medium")
        local = Route("ollama", "qwen3:4b", window=8192, options={"contextWindow": 8192})
        compact = prepare(local, request, "auto")
        self.assertLess(len(compact.tools[0].description), len(tool.description))
        self.assertEqual(compact.tools[0].schema["properties"]["description"], {"type": "string"})
        self.assertIn("title", tool.schema["properties"]["description"])
        self.assertEqual(request.system, "start")
        self.assertEqual(prepare(local, request, "off"), request)
        payload = create(local).payload(compact)[2]
        self.assertIs(payload["think"], True)
        self.assertEqual(payload["options"]["num_ctx"], 8192)
        gemini = Route("gemini", "gemini-2.5-flash")
        payload = create(gemini).payload(prepare(gemini, request, "auto"))[2]
        self.assertEqual(payload["generationConfig"]["thinkingConfig"], {"thinkingBudget": 4096})
        for kind, marker in (
            ("anthropic", "tool_use"),
            ("openai", "parameters"),
            ("responses", "function"),
            ("gemini", "functionCall"),
        ):
            self.assertIn(marker, prepare(Route(kind, "test"), request, "auto").system)
