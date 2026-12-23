import json
import threading

from kiso import Agent, Call, Options, Policy, Reply, Tool
from kiso.providers import Script
from kiso.util import KisoError
from tests.test_core import Fixture


class TeamTest(Fixture):
    def agent(self, provider, **kwargs):
        agent = Agent(
            self.config,
            store=self.db,
            route=self.config.route(backend="script"),
            provider=provider,
            **kwargs,
        )
        self.addCleanup(agent.close)
        return agent

    def test_read_only_includes_extensions_and_children(self):
        invoked = []
        custom = Call("SideEffect", {})
        p = Script(
            [
                Reply(calls=[Call("Agent", {"prompt": "inspect"})]),
                Reply(calls=[custom, Call("Write", {"file_path": "x", "content": "bad"})]),
                "checked",
                Reply(
                    calls=[
                        Call("SideEffect", {}),
                        Call("TaskStop", {"task_id": "3"}),
                        Call(
                            "Workflow", {"steps": [{"prompt": "check"}], "run_in_background": True}
                        ),
                    ]
                ),
                "done",
                Reply(calls=[Call("SideEffect", {})]),
                "allowed",
            ]
        )
        a = self.agent(
            p, policy=Policy(self.config, allow=["SideEffect", "Workflow"], mode="acceptEdits")
        )
        a.register_tool(
            Tool("SideEffect", "A callback", {"type": "object"}), lambda x: invoked.append(True)
        )
        r = a.query("review", read_only=True)
        self.assertFalse(r.is_error, r.result)
        self.assertEqual(len(r.permission_denials), 3)
        self.assertFalse((self.root / "x").exists())
        self.assertFalse(invoked)
        for req in p.requests:
            names = {t.name for t in req.tools}
            self.assertFalse(
                names.intersection({"Write", "SideEffect", "TaskStop", "Bash", "Monitor"})
            )
        self.assertFalse(a.query("normal").is_error)
        self.assertEqual(invoked, [True])

    def test_background_review_stays_read_only(self):
        started = threading.Event()
        allow_return = threading.Event()
        denied = []

        class Inspect:
            def complete(self, req, delta):
                if req.messages[0].text == "review":
                    if len(req.messages) == 1:
                        return Reply(
                            calls=[Call("Agent", {"prompt": "child", "run_in_background": True})]
                        )
                    return Reply("queued")
                if len(req.messages) == 1:
                    started.set()
                    allow_return.wait(4)
                    return Reply(calls=[Call("Write", {"file_path": "x", "content": "wrong"})])
                denied.append(req.messages[-1].error)
                return Reply("reported")

        a = self.agent(Inspect(), policy=Policy(self.config, mode="acceptEdits"))
        self.assertFalse(a.query("review", read_only=True).is_error)
        self.assertTrue(started.wait(2))
        self.assertFalse(a.policy.review)
        allow_return.set()
        job = a.jobs.get(a.sid, a.jobs.list(a.sid)[0]["task_id"])
        result = job.wait(4)
        self.assertIn("reported", result.text)
        self.assertEqual(denied, [True])
        self.assertFalse((self.root / "x").exists())

    def test_resume_across_processes(self):
        p = Script(["first answer", "second answer"])
        a = self.agent(p)
        first = a.runner.call(
            Call(
                "Agent",
                {"name": "qa", "prompt": "first", "subagent_type": "Explore", "effort": "low"},
            )
        )
        self.assertFalse(first.error, first.text)
        identity = first.details["id"]
        self.assertEqual(p.requests[0].effort, "low")
        a.close()
        b = self.agent(p, resume=a.sid)
        self.assertEqual(b.team.list()["members"][-1]["id"], identity)
        result = b.team.send("qa", "second")
        job = b.jobs.get(b.sid, result["resumed"][0]["task_id"])
        self.assertIn("second answer", job.wait(2).text)
        self.assertEqual(p.requests[-1].effort, "low")
        self.assertEqual(
            [m.text for m in p.requests[-1].messages], ["first", "first answer", "second"]
        )
        self.assertEqual(b.notifications()[0]["status"], "completed")
        self.assertEqual(b.notifications(), [])
        self.assertEqual(b.store.history(a.sid), [])

    def test_resume_respects_new_constraints(self):
        a = self.agent(Script(["first answer"]))
        a.runner.call(Call("Agent", {"name": "qa", "prompt": "first", "subagent_type": "Explore"}))
        a.close()
        b = self.agent(
            Script(["not expected"]),
            resume=a.sid,
            policy=Policy(self.config, deny=["Agent(Explore)"]),
        )
        out = b.runner.call(
            Call("Agent", {"resume": "qa", "prompt": "again", "subagent_type": "Plan"})
        )
        self.assertTrue(out.error)
        self.assertIn("denied", out.text)
        self.assertFalse(b.engine.provider.requests)

    def test_inbox_and_broadcast(self):
        a = self.agent(Script([]))
        with self.assertRaises(KisoError):
            a.team.send("missing", "hello")
        with self.assertRaises(KisoError):
            a.team.send("lead", "hello")
        other = a.store.new(self.root, "other", parent=a.sid, kind="agent")
        a.team.members["other"] = {"id": other, "status": "active", "name": "other"}
        self.assertEqual(a.team.send("*", "notice")["queued"], ["other"])
        self.assertEqual(a.store.receive(other)[0]["text"], "notice")
        self.assertFalse(a.store.receive(other))

    def test_parallel_and_shared_budget(self):
        barrier = threading.Barrier(2, timeout=3)

        def answer(req):
            barrier.wait()
            return "processed " + req.messages[-1].text

        p = Script([answer, answer])
        a = self.agent(p, policy=Policy(self.config, allow=["Workflow"]))
        out = a.runner.call(
            Call("Workflow", {"steps": [{"agent": "Explore", "prompt": "a"}, {"prompt": "b"}]})
        )
        self.assertFalse(out.error, out.text)
        results = json.loads(out.text)
        self.assertIn("processed a", results[0]["result"])
        self.assertIn("processed b", results[1]["result"])
        self.assertEqual(len(a.store.children(a.sid)), 2)
        self.assertEqual(a.engine.meter.per_model["script:script"]["requests"], 2)

    def test_background_does_not_prompt(self):
        def forbidden(*args):
            self.fail("background work asked the terminal")

        p = Script([Reply(calls=[Call("Write", {"file_path": "x", "content": "no"})]), "finished"])
        a = self.agent(p, policy=Policy(self.config, allow=["Workflow"]), approve=forbidden)
        out = a.runner.call(
            Call("Workflow", {"steps": [{"prompt": "test"}], "run_in_background": True})
        )
        self.assertFalse(out.error, out.text)
        job = a.jobs.get(a.sid, json.loads(out.text)["task_id"])
        result = job.wait(4)
        self.assertEqual(job.status, "completed", result.text)
        self.assertIn("finished", result.text)
        self.assertFalse((self.root / "x").exists())
        self.assertTrue(p.requests[-1].messages[-1].error)

    def test_workflow_cancellation(self):
        starting = threading.Event()

        def first(_):
            starting.set()
            return Reply(calls=[Call("Bash", {"command": "sleep 60"})])

        p = Script([first])
        a = self.agent(p, policy=Policy(self.config, allow=["Workflow", "Bash"]))
        out = a.runner.call(
            Call("Workflow", {"steps": [{"prompt": "wait"}], "run_in_background": True})
        )
        job = a.jobs.get(a.sid, json.loads(out.text)["task_id"])
        self.assertTrue(starting.wait(3))
        self.assertEqual(a.jobs.stop(a.sid, job.id)["status"], "stopped")
        self.assertEqual(a.team.list()["members"][-1]["status"], "stopped")
        with self.assertRaises(KisoError):
            a.team.send(a.team.list()["members"][-1]["name"], "again")

    def test_handback_and_limits(self):
        p = Script([Reply(calls=[Call("SubagentHandback", {"message": "complete"})])])
        a = self.agent(p, policy=Policy(self.config, mode="auto"))
        self.assertNotIn("SubagentHandback", a.runner.available())
        out = a.runner.call(Call("Agent", {"prompt": "qa", "name": "qa"}))
        self.assertFalse(out.error, out.text)
        self.assertIn("complete", out.text)
        self.assertTrue(a.runner.call(Call("Agent", {"prompt": "again", "name": "qa"})).error)
        self.assertTrue(
            a.runner.call(Call("Agent", {"prompt": "aa", "model": "openai:secret"})).error
        )
        b = self.agent(Script(["no"]), options=Options(max_depth=0))
        self.assertTrue(b.runner.call(Call("Agent", {"prompt": "go"})).error)

    def test_bundled_research(self):
        from kiso.commands import run_recipe

        def collect(req):
            self.assertEqual({t.name for t in req.tools}, {"WebSearch", "WebFetch"})
            return "source report"

        p = Script([collect, collect, collect, "cited answer"])
        a = self.agent(p, policy=Policy(self.config, allow=["Workflow"]))
        result = run_recipe(a, "deep-research", "Which one?")
        self.assertFalse(result.is_error, result.result)
        self.assertEqual(result.result, "cited answer")
        self.assertEqual(len(p.requests), 4)
        self.assertEqual(p.requests[-1].messages[-1].text.count("source report"), 3)
        self.assertNotIn("Write", {t.name for t in p.requests[-1].tools})
        self.assertIn("Write", a.runner.available())

    def test_review_diff_and_policy(self):
        import shutil
        import subprocess

        from kiso.commands import run_recipe

        if not shutil.which("git"):
            self.skipTest("Git unavailable")

        def git(*args):
            subprocess.run(
                [
                    "git",
                    "-c",
                    "user.name=Test",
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
        for f in ("app.py", ".env", "private", "日本語.py"):
            (self.root / f).write_text("old line\n")
        git("add", ".")
        git("commit", "-m", "initial")
        for f in ("app.py", ".env", "private", "日本語.py"):
            (self.root / f).write_text("changed in " + f + "\n")
        p = Script(
            [
                "a",
                "b",
                "c",
                Reply(calls=[Call("Write", {"file_path": "do-not-write", "content": "bad"})]),
                "reviewed",
            ]
        )
        a = self.agent(
            p,
            policy=Policy(
                self.config, mode="acceptEdits", allow=["Workflow"], deny=["Read(/private)"]
            ),
        )
        result = run_recipe(a, "ultrareview", "")
        self.assertFalse(result.is_error, result.result)
        self.assertFalse((self.root / "do-not-write").exists())
        self.assertEqual(len(result.permission_denials), 1)
        for req in p.requests:
            text = req.messages[0].text
            self.assertNotIn("changed in .env", text)
            self.assertNotIn("changed in private", text)
            self.assertIn("changed in app.py", text)
            self.assertIn("changed in 日本語.py", text)
            self.assertNotIn("Bash", {t.name for t in req.tools})
