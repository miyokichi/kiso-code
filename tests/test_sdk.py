import asyncio
import socket
import tempfile
import threading
import unittest
from pathlib import Path

from kiso import AsyncAgent, Call, Config, Options, Policy, Reply, query_stream, register, tool
from kiso.providers import Script
from kiso.providers.http import HTTPProvider


class SDK(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        # Some restricted CI sandboxes allow socketpair creation but block send().
        # asyncio uses this exact mechanism to wake the loop from worker threads.
        try:
            left, right = socket.socketpair()
            with left, right:
                left.send(b"x")
        except PermissionError:
            raise unittest.SkipTest("asyncio cross-thread notifications are disabled")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.p = Path(temp.name)
        self.c = Config.load(self.p, home=self.p / "user")

    async def test_local_navigation_undo_and_privacy(self):
        code = self.p / "code.py"
        code.write_text("x = 1\ndef func():\n    return x\n")
        provider = Script(["ok"])
        async with AsyncAgent(
            self.c, route=self.c.route(backend="script"), provider=provider
        ) as client:
            symbols = await client.project_map("func", limit=2)
            symbol = symbols["items"][0]
            preview = await client.preview_file(symbol["path"], symbol["first"], symbol["last"])
            self.assertEqual(preview["reference"], "@code.py#L2-L3")
            self.assertFalse(provider.requests)
            await client.query("inspect " + preview["reference"])
            result = await client.search_history("inspect", current_only=True)
            self.assertEqual(result["matches"][0]["snippet"], "inspect @code.py#L2-L3")
            session = client.session
            session.files.checkpoint = session.store.checkpoint(session.sid, "followup")
            session.files.edit("Write", {"file_path": "note.md", "content": "test"})
            plan = await client.undo_file("note.md")
            self.assertTrue(plan["delete"])
            self.assertEqual(len((await client.diff())["files"]), 1)
            await client.undo_file("note.md", dry_run=False, revision=plan["revision"])
            self.assertFalse((self.p / "note.md").exists())
            self.assertTrue(code.exists())
            self.assertEqual(len(provider.requests), 1)

    async def test_stream(self):
        it = query_stream(
            "test",
            config=self.c,
            route=self.c.route(backend="demo"),
            options=Options(persist=False),
        )
        seen = [e async for e in it]
        self.assertEqual(seen[0]["subtype"], "init")
        self.assertEqual(seen[-1]["type"], "result")
        self.assertIn("stream_event", [e["type"] for e in seen])

    async def test_switch_on_result_with_retained_stream(self):
        async with AsyncAgent(self.c, route=self.c.route("demo:first")) as a:
            stream = a.stream("first")
            try:
                async for event in stream:
                    if event["type"] == "result":
                        route = await asyncio.wait_for(a.switch_model("demo:second"), timeout=1)
                        self.assertEqual(route.name, "demo:second")
                        break
                result = await asyncio.wait_for(a.query("next"), timeout=1)
                self.assertEqual(result.model, "demo:second")
                self.assertEqual(event["session_id"], result.session_id)
                self.assertEqual([e async for e in stream], [])
            finally:
                await stream.aclose()

    async def test_close_can_finish_a_retained_stream(self):
        agent = AsyncAgent(self.c, route=self.c.route("demo:first"))
        stream = agent.stream("one turn")
        try:
            item = await anext(stream)
            self.assertEqual(item["subtype"], "init")
            await asyncio.wait_for(agent.close(), timeout=1)
            self.assertTrue(agent.session.closed)
        finally:
            await stream.aclose()
            await agent.close()

    async def test_cancel_queued_stream_does_not_interrupt_active_request(self):
        waiting = asyncio.Event()
        release = asyncio.Event()

        async def answer(questions):
            waiting.set()
            await release.wait()
            return {"answer": "yes"}

        provider = Script(
            [
                Reply(calls=[Call("AskUserQuestion", {"questions": [{"question": "Proceed?"}]})]),
                "finished",
                "after",
            ]
        )
        async with AsyncAgent(self.c, provider=provider, ask_async=answer) as agent:
            first = asyncio.create_task(agent.query("first"))
            try:
                await asyncio.wait_for(waiting.wait(), 2)
                queued = agent.stream("queued")
                receiving = asyncio.create_task(anext(queued))
                await asyncio.sleep(0)
                await asyncio.sleep(0)
                receiving.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await receiving
                self.assertFalse(agent.session.cancel.is_set())
            finally:
                release.set()
            result = await asyncio.wait_for(first, 2)
            self.assertEqual(result.result, "finished")
            self.assertEqual((await agent.query("next")).result, "after")
            self.assertNotIn("queued", agent.session.transcript())

    async def test_close_stream_during_approval_cancels_and_restores_callback(self):
        ready = asyncio.Event()
        ended = asyncio.Event()
        received = []

        async def approve(name, args, context):
            ready.set()
            try:
                await asyncio.Event().wait()
            finally:
                ended.set()

        provider = Script(
            [
                Reply(calls=[Call("Write", {"file_path": "never", "content": "data"})]),
                "continued",
            ]
        )
        async with AsyncAgent(
            self.c, provider=provider, approve_async=approve, emit=received.append
        ) as agent:
            stream = agent.stream("first")
            await anext(stream)
            await asyncio.wait_for(ready.wait(), 2)
            await asyncio.wait_for(stream.aclose(), 2)
            await asyncio.wait_for(ended.wait(), 2)
            self.assertFalse((self.p / "never").exists())
            self.assertEqual(agent.session._emit, received.append)
            self.assertEqual((await agent.query("next")).result, "continued")

    async def test_async_user_approval(self):
        approvals = []

        async def allow(name, args, context):
            approvals.append(name)
            return True

        async def ask(questions):
            return {"user": "yes"}

        @tool("Greeting", "greet", {"type": "object"})
        def greet(args):
            return "Hello"

        provider = Script(
            [
                Reply(
                    calls=[
                        Call("Greeting", {}),
                        Call("AskUserQuestion", {"questions": [{"question": "Ready?"}]}),
                    ]
                ),
                "ok",
            ]
        )
        async with AsyncAgent(
            self.c, provider=provider, ask_async=ask, approve_async=allow
        ) as user:
            register(user.session, greet)
            result = await user.query("hello")
            self.assertFalse(result.is_error, result.result)
            self.assertEqual(approvals, ["Greeting"])
            self.assertEqual(provider.requests[-1].messages[-2].text, "Hello")
            self.assertIn("yes", provider.requests[-1].messages[-1].text)
            route = await user.switch_model(backend="demo")
            self.assertEqual(route.backend, "demo")

    async def test_async_read_only(self):
        (self.p / "notes").write_text("private content")
        provider = Script(
            [Reply(calls=[Call("Write", {"file_path": "bad", "content": "bad"})]), "ok", "next"]
        )
        p = Policy(self.c, mode="acceptEdits")
        async with AsyncAgent(self.c, provider=provider, policy=p) as a:
            result = await a.query("@notes", manual=False, read_only=True)
            self.assertTrue(result.permission_denials)
            self.assertFalse((self.p / "bad").exists())
            self.assertEqual(provider.requests[0].messages[0].text, "@notes")
            events = [e async for e in a.stream("again", read_only=True)]
            self.assertEqual(events[-1]["result"], "next")
            self.assertNotIn("Write", {t.name for t in provider.requests[-1].tools})
            self.assertTrue(p.visible("Write"))
            other = Script(["third"])
            await a.switch_provider(self.c.route("demo:alternate"), other)
            third = await a.query("third request")
            self.assertEqual((third.model, third.result), ("demo:alternate", "third"))
            self.assertEqual(other.requests[0].messages[0].text, "@notes")

    async def test_cancel_before_first_token(self):
        event = threading.Event()
        ready = threading.Event()

        class Slow(HTTPProvider):
            def complete(self, request, delta):
                ready.set()
                event.wait(5)
                return Reply(calls=[Call("Write", {"file_path": "bad", "content": "bad"})])

        async with AsyncAgent(
            self.c,
            provider=Slow(self.c.route(backend="openai")),
            policy=Policy(self.c, mode="acceptEdits"),
        ) as a:
            task = asyncio.create_task(a.query("test"))
            try:
                self.assertTrue(await asyncio.to_thread(ready.wait, 1))
                a.interrupt()
                result = await asyncio.wait_for(task, timeout=1)
                self.assertEqual(result.subtype, "interrupted")
            finally:
                event.set()
        self.assertFalse((self.p / "bad").exists())
