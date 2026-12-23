from pathlib import Path

from kiso.agent import Agent, Options
from kiso.config import Config
from kiso.permissions import Policy
from kiso.providers import Script
from kiso.types import Call, Reply, Tool, Usage
from kiso.util import KisoError
from tests.test_core import Fixture


def call(name, /, **args):
    return Reply(calls=[Call(name, args)], stop="tool_use")


class TestAgent(Fixture):
    def agent(self, script, *, opts=None, config=None, policy=None, mode="default", **kwargs):
        c = config or self.config
        a = Agent(
            c,
            route=c.route(backend="script"),
            provider=Script(script),
            options=opts,
            policy=policy or Policy(c, mode=mode),
            store=self.db,
            **kwargs,
        )
        self.addCleanup(a.close)
        return a

    def test_changes_and_resume(self):
        script = [
            call("Write", file_path="one", content="aaa"),
            call("Read", file_path="one"),
            call("Edit", file_path="one", old_string="a", new_string="b", replace_all=True),
            "done",
        ]
        events = []
        a = self.agent(script, mode="acceptEdits", emit=events.append, name="test")
        r = a.query("change")
        self.assertFalse(r.is_error, r.result)
        self.assertEqual((self.root / "one").read_text(), "bbb")
        self.assertFalse(any(m.error for m in self.db.history(a.sid)))
        self.assertEqual(r.num_turns, 4)
        self.assertEqual(events[0]["subtype"], "init")
        self.assertEqual(events[-1]["type"], "result")
        self.assertEqual(len([e for e in events if e["type"] == "assistant"]), 4)
        b = self.agent(["next"], resume="test")
        self.assertEqual(b.query("again").result, "next")
        self.assertIn("done", [m.text for m in b.engine.provider.requests[0].messages])
        self.assertEqual(b.rewind(), [str(self.root / "one")])
        self.assertFalse((self.root / "one").exists())
        self.assertFalse(self.db.history(a.sid))

    def test_required_tool_reminds_once_and_never_runs_markdown(self):
        doc = self.root / "file.txt"
        doc.write_text("initial")
        example = (
            '```json\n{"name":"Write","arguments":{"file_path":"unasked","content":"bad"}}\n```'
        )
        a = self.agent(
            [
                example,
                call("Read", file_path="file.txt"),
                call("Edit", file_path="file.txt", old_string="initial", new_string="correct"),
                "now done",
                "done",
                "done",
            ],
            opts=Options(required_tools=["Read", "Edit"]),
            mode="acceptEdits",
        )
        out = a.query("change")
        self.assertFalse(out.is_error, out.result)
        self.assertEqual(out.tool_successes, {"Read": 1, "Edit": 1})
        self.assertEqual(doc.read_text(), "correct")
        self.assertFalse((self.root / "unasked").exists())
        second = a.query("different request")
        self.assertEqual(second.num_turns, 2)
        self.assertEqual(second.subtype, "error_required_tools")
        self.assertTrue(second.is_error)
        self.assertFalse(second.tool_successes)

    def test_required_does_not_grant_or_repeat_denied_actions(self):
        a = self.agent(
            [call("Write", file_path="no", content="not allowed"), "done"],
            opts=Options(required_tools=["Write"]),
            mode="dontAsk",
        )
        out = a.query("write")
        self.assertEqual(out.subtype, "error_required_tools")
        self.assertEqual(out.num_turns, 2)
        self.assertEqual(len(out.permission_denials), 1)
        self.assertFalse((self.root / "no").exists())
        self.assertEqual(a.engine.provider.requests[-1].pending_tools, ())

    def test_required_schema_allows_refusal_without_retry(self):
        from kiso.providers.codec import ToolCodec

        a = self.agent(
            ['{"step":{"name":null,"reason":"No path was specified."}}'],
            opts=Options(required_tools=["Write"]),
        )
        script = a.engine.provider
        a.engine.provider = ToolCodec(script, "schema", False)
        result = a.query("write")
        self.assertTrue(result.is_error)
        self.assertEqual(result.num_turns, 1)
        self.assertEqual(result.subtype, "error_required_tools")
        self.assertIn("No path was specified", result.result)
        self.assertFalse(result.tool_successes)
        self.assertFalse(result.permission_denials)
        self.assertEqual(script.requests[0].pending_tools, ("Write",))

    def test_schema_required_only_until_success(self):
        from kiso.providers.codec import ToolCodec

        doc = self.root / "note"
        doc.write_text("before")
        a = self.agent(
            [
                '{"step":{"name":"Read","parameters":{"file_path":"note"}}}',
                '{"step":{"name":"Edit","parameters":{"file_path":"note","old_string":"before","new_string":"after"}}}',
                '{"step":{"answer":"done"}}',
            ],
            opts=Options(required_tools=["Read", "Edit"]),
            mode="acceptEdits",
        )
        script = a.engine.provider
        a.engine.provider = ToolCodec(script, "schema", False)
        result = a.query("edit note")
        self.assertFalse(result.is_error, result.result)
        self.assertEqual(doc.read_text(), "after")
        self.assertEqual(result.tool_successes, {"Read": 1, "Edit": 1})
        self.assertEqual(
            [r.pending_tools for r in script.requests], [("Read", "Edit"), ("Edit",), ()]
        )
        for r in script.requests:
            terminal = r.response_schema["properties"]["step"]["anyOf"][-1]
            self.assertEqual(
                terminal["required"], ["name", "reason"] if r.pending_tools else ["answer"]
            )

    def test_required_error_and_unavailable(self):
        a = self.agent(
            [call("Read", file_path="nonexistent"), "done"], opts=Options(required_tools=["Read"])
        )
        out = a.query("read")
        self.assertEqual(out.subtype, "error_required_tools")
        self.assertEqual(out.num_turns, 2)
        self.assertFalse(out.tool_successes)
        a.options.required_tools = ["Missing"]
        out = a.query("unavailable")
        self.assertEqual(out.subtype, "error_required_tools")
        self.assertEqual(out.num_turns, 0)

    def test_stops_repeated_identical_tool_failures(self):
        errors = [call("Read", file_path="missing") for _ in range(3)]
        result = self.agent(errors).query("read")
        self.assertTrue(result.is_error)
        self.assertEqual(result.subtype, "error_repeated_tool_failure")
        self.assertEqual(result.num_turns, 3)
        self.assertEqual(result.tool_successes, {})

    def test_repeated_failure_counter_resets(self):
        (self.root / "good").write_text("ok")
        bad = call("Read", file_path="missing")
        agent = self.agent(
            [
                bad,
                bad,
                call("Read", file_path="good"),
                bad,
                bad,
                call("Read", file_path="other"),
                "done",
            ]
        )
        out = agent.query("check")
        self.assertEqual(out.tool_successes, {"Read": 1})
        self.assertFalse(out.is_error, out.result)
        free = self.agent([bad] * 4 + ["done"], opts=Options(repeat_error_limit=0))
        self.assertFalse(free.query("check").is_error)

    def test_ask_and_hidden(self):
        agent = self.agent([call("Write", file_path="f", content="test"), "response"])
        r = agent.query("do")
        self.assertEqual(len(r.permission_denials), 1)
        self.assertFalse((self.root / "f").exists())
        self.assertTrue(agent.engine.provider.requests[1].messages[-1].error)
        p = Policy(self.config, mode="acceptEdits", tools="Read,Glob")
        out = self.agent([call("Write", file_path="x", content="no"), "done"], policy=p)
        self.assertEqual(len(out.query("do").permission_denials), 1)
        self.assertEqual({t.name for t in out.engine.provider.requests[0].tools}, {"Read", "Glob"})

    def test_batch_approval_and_prepared_edit(self):
        p = self.root / "x"
        p.write_text("old")

        def approve(name, args, ctx):
            self.assertIn("+new", ctx["diff"])
            p.write_text("outside")
            return True

        a = self.agent(
            [
                Reply(
                    calls=[
                        Call("Read", {"file_path": "x"}),
                        Call("Write", {"file_path": "x", "content": "new"}),
                    ]
                ),
                "done",
            ],
            approve=approve,
        )
        self.assertFalse(a.query("change").is_error)
        self.assertEqual(p.read_text(), "outside")
        self.assertIn("changed on disk", self.db.history(a.sid)[-2].text)

    def test_ask_plan(self):
        prompts = []

        def approve(name, args, ctx):
            prompts.append(name)
            return True

        a = self.agent(
            [
                call("EnterPlanMode"),
                call("Write", file_path="no", content="no"),
                call("ExitPlanMode", plan="do it"),
                call("Write", file_path="yes", content="yes"),
                "ok",
            ],
            mode="acceptEdits",
            approve=approve,
        )
        r = a.query("plan")
        self.assertEqual(prompts, ["ExitPlanMode"])
        self.assertEqual(len(r.permission_denials), 1)
        self.assertFalse((self.root / "no").exists())
        self.assertTrue((self.root / "yes").exists())

    def test_hooks_cannot_override_deny(self):
        p = Policy(self.config, deny=["Write(/locked)"])
        a = self.agent([call("Write", file_path="x", content="abc"), "ok"], policy=p)
        a.on(
            "PreToolUse",
            lambda _: {
                "hookSpecificOutput": {
                    "permissionDecision": "allow",
                    "updatedInput": {"file_path": "locked", "content": "abc"},
                }
            },
        )
        r = a.query("write")
        self.assertEqual(len(r.permission_denials), 1)
        self.assertFalse((self.root / "locked").exists())

    def test_hook_results_and_stop(self):
        a = self.agent([call("Glob", pattern="*"), "first", "second"])
        a.on("PostToolUse", lambda _: {"hookSpecificOutput": {"updatedToolOutput": "filtered"}})
        a.on(
            "Stop",
            lambda e: (
                {} if e["stop_hook_active"] else {"decision": "block", "reason": "keep going"}
            ),
        )
        self.assertEqual(a.query("test").result, "second")
        self.assertEqual(a.engine.provider.requests[1].messages[-1].text, "filtered")
        self.assertIn("keep going", a.engine.provider.requests[2].messages[-1].text)

    def test_schema_and_limit(self):
        opts = Options(
            schema={"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]}
        )
        a = self.agent(["bad", '{"n":false}', '```json\n{"n":1}\n```'], opts=opts)
        r = a.query("number")
        self.assertFalse(r.is_error, r.result)
        self.assertEqual(r.structured_output, {"n": 1})
        b = self.agent(["bad"] * 3, opts=opts)
        self.assertEqual(b.query("number").subtype, "error_max_structured_output_retries")
        a = self.agent([call("Glob", pattern="*")], opts=Options(max_turns=1))
        self.assertEqual(a.query("test").subtype, "error_max_turns")

    def test_budget(self):
        a = self.agent(
            [Reply(calls=[Call("Write", {"file_path": "x", "content": "a"})], usage=Usage(10, 10))],
            opts=Options(max_budget=0.1),
            mode="acceptEdits",
        )
        a.engine.route = a.engine.route.change(prices=[10000, 10000])
        r = a.query("work")
        self.assertTrue(r.is_error)
        self.assertEqual(r.total_cost_usd, 0.2)
        self.assertEqual(r.subtype, "error_max_budget_usd")
        self.assertFalse((self.root / "x").exists())
        self.assertEqual(self.db.history(a.sid)[-1].role, "tool")
        a = self.agent(["ok"], opts=Options(max_budget=0.01))
        a.engine.route = a.engine.route.change(prices=None)
        self.assertTrue(a.query("test").is_error)
        self.assertEqual(a.engine.provider.requests, [])

    def test_fallback_only_on_transient(self):
        opts = Options(fallbacks=[self.config.route(backend="demo")])
        p = Policy(self.config, tools="")
        a = self.agent([{"error": "bad", "status": 401}], opts=opts, policy=p)
        self.assertTrue(a.query("test").is_error)
        a = self.agent([{"error": "retry", "transient": True}], opts=opts, policy=p)
        self.assertIn("offline demo", a.query("test").result)

    def test_custom_tool(self):
        a = self.agent([call("Double", n=3), "ok"], policy=Policy(self.config, allow=["Double"]))
        a.register_tool(Tool("Double", "multiply", {"type": "object"}), lambda args: args["n"] * 2)
        a.query("test")
        self.assertEqual(a.engine.provider.requests[1].messages[-1].text, "6")

    def test_agent_isolation_and_budget(self):
        a = self.agent(
            [
                call("Agent", subagent_type="Explore", prompt="find", name="read-only"),
                call("Write", file_path="x", content="bad"),
                "child",
                "parent",
            ],
            mode="acceptEdits",
        )
        r = a.query("research")
        self.assertEqual(r.result, "parent")
        self.assertFalse((self.root / "x").exists())
        self.assertEqual(r.modelUsage["script:script"]["requests"], 4)
        self.assertIn("child", a.engine.provider.requests[-1].messages[-1].text)
        self.assertNotIn("Write", [t.name for t in a.engine.provider.requests[1].tools])
        self.assertEqual(a.team.list()["members"][-1]["status"], "idle")
        self.assertEqual(len(a.engine.provider.requests[1].messages), 1)

    def test_goal(self):
        a = self.agent(["first", '{"done":false,"next":"missing checks"}', "next", '{"done":true}'])
        a.goal = "checks pass"
        r = a.query("test")
        self.assertEqual(r.num_turns, 2)
        self.assertEqual(r.result, "next")
        self.assertFalse(a.goal)

    def test_headless_no_disk(self):
        cfg = Config.load(self.root, home=self.root / "hidden")
        with Agent(cfg, options=Options(persist=False), route=cfg.route(backend="demo")) as a:
            self.assertFalse(a.query("demo").is_error)
        self.assertFalse(cfg.home.exists())

    def test_interrupt_repair(self):
        def broken(_):
            raise KeyboardInterrupt()

        a = self.agent(
            [call("Interrupt"), "recovered"], policy=Policy(self.config, allow=["Interrupt"])
        )
        a.register_tool(Tool("Interrupt", "interrupt", {"type": "object"}), broken)
        self.assertEqual(a.query("test").subtype, "interrupted")
        self.assertEqual(self.db.history(a.sid)[-1].role, "tool")
        self.assertEqual(a.query("continue").result, "recovered")

    def test_attachment(self):
        (self.root / "log.txt").write_text("first\nsecond")
        (self.root / ".env").write_text("SECRET=xyz")
        a = self.agent(["done"])
        a.query("summarize @log.txt @.env")
        prompt = a.engine.provider.requests[0].messages[-1].text
        self.assertIn("second", prompt)
        self.assertNotIn("SECRET", prompt)

    def test_truncated_reply(self):
        a = self.agent(
            [Reply(calls=[Call("Write", {"file_path": "x", "content": "bad"})], stop="length")],
            mode="acceptEdits",
        )
        self.assertEqual(a.query("test").subtype, "error_output_limit")
        self.assertFalse((self.root / "x").exists())

    def test_memory_compact(self):
        a = self.agent(["long answer" * 100, "other"])
        a.query("question")
        a.engine.compact()
        self.assertEqual(len(a.store.history(a.sid)), 1)
        self.assertIn("summary", a.store.history(a.sid)[0].text)
        self.assertEqual(a.query("more").result, "other")
        self.assertGreater(len(a.store.history(a.sid, full=True)), len(a.store.history(a.sid)))

    def test_no_silent_endpoint_change(self):
        c = self.config
        meta = c.route(
            backend="openai", model="local", base_url="http://127.0.0.1:4100/v1"
        ).metadata()
        with self.assertRaisesRegex(KisoError, "endpoint"):
            c.restored_route(meta)
        route = c.route(backend="ollama", model="local:tag")
        self.assertEqual(c.restored_route(route.metadata()).name, route.name)

    def test_git_worktree_resume(self):
        import shutil
        import subprocess

        if not shutil.which("git"):
            self.skipTest("git required")

        def git(*args):
            subprocess.run(
                [
                    "git",
                    "-c",
                    "user.name=Tests",
                    "-c",
                    "user.email=test@example.invalid",
                    "-c",
                    "commit.gpgsign=false",
                    *args,
                ],
                cwd=self.root,
                check=True,
                capture_output=True,
            )

        git("init")
        (self.root / "test").write_text("first")
        git("add", "test")
        git("commit", "-m", "initial")
        a = self.agent(["ok"])
        target = Path(a.enter_worktree("review")["path"])
        self.assertTrue((target / "test").is_file())
        b = self.agent(["ok"], resume=a.sid)
        self.assertEqual(b.policy.cwd, target)
        (target / "draft").write_text("uncommitted")
        with self.assertRaisesRegex(KisoError, "local or ignored"):
            b.exit_worktree("remove")
        self.assertTrue((target / "draft").exists())
        b.exit_worktree()
        self.assertEqual(b.policy.cwd, self.root)
        self.assertFalse(self.db.info(a.sid)["meta"].get("worktree"))

    def test_prompt_snapshot(self):
        a = self.agent(["first"], opts=Options(system="original", append_system="append"))
        a.query("one")
        b = self.agent(["second"], opts=Options(system="changed"), resume=a.sid)
        b.query("two")
        self.assertEqual(b.engine.provider.requests[0].system, "original\n\nappend")
        c = self.agent(
            ["third"], opts=Options(system="changed", prompt_snapshot=False), resume=a.sid
        )
        c.query("three")
        self.assertEqual(c.engine.provider.requests[0].system, "changed")

    def test_separate_context(self):
        (self.root / "CLAUDE.md").write_text("example instruction")
        a = self.agent(["first"], opts=Options(separate_context=True))
        a.query("test")
        request = a.engine.provider.requests[0]
        self.assertNotIn("example instruction", request.system)
        self.assertIn("example instruction", request.messages[0].text)
