"""Exercise the control surface, including the asynchronous permission path."""

import base64
import http.client
import json
import threading
from unittest.mock import patch

from kiso.agent import Agent
from kiso.config import Config
from kiso.providers import Script
from kiso.server import Control, create_server
from kiso.types import Call, Media, Message, Reply
from kiso.util import KisoError, dumps
from tests.test_core import Fixture


class TestPanel(Fixture):
    def test_commands_and_safe_file_completion(self):
        self.setup_control()
        (self.root / "guide book.txt").write_text("a")
        (self.root / ".env").write_text("SAMPLE_KEY=private-marker")
        (self.root / ".git").mkdir(exist_ok=True)
        paths = self.control.action("/api/complete", {"prefix": "@"})["paths"]
        self.assertIn('@"guide book.txt"', paths)
        self.assertNotIn("@.env", paths)
        self.assertNotIn("@.git/", paths)
        self.assertEqual(self.control.action("/api/complete", {"prefix": "@../"})["paths"], [])
        with self.assertRaises(KisoError):
            self.control.action("/api/complete", {"prefix": ["a"]})
        menu = self.control.action("/api/complete", {"prefix": "/"})["commands"]
        self.assertIn("verify", menu)
        self.assertIn("refactor", menu)
        self.assertNotIn("exit", menu)
        self.assertFalse(self.control.state()["jobs"])
        self.assertNotIn("private-marker", dumps(self.control.state()))
        self.agent.options.disable_slash = True
        self.assertFalse(self.control.action("/api/complete", {"prefix": "/"})["commands"])

    def test_search_is_read_only_and_distinct_from_browser_commands(self):
        self.setup_control()
        self.assertNotIn("/login", self.control.command("/help"))
        self.assertIn("端末版", self.control.command("/help /login"))
        self.assertIn("old_string", self.control.command("/help Edit"))
        self.assertEqual(self.agent.store.history(self.agent.sid), [])

    def test_code_preview_checks_catalog_and_never_grants_a_write(self):
        self.setup_control()
        path = self.root / "my code.py"
        path.write_text("secret_before\nclass Example:\n    pass\nsecret_after\n")
        (self.root / ".env").write_text("private-marker")
        action = self.control.action
        project = action("/api/project", {})
        self.assertIn('@"my code.py"#L2-L3', dumps(project).replace('\\"', '"'))
        self.assertNotIn("secret", dumps(project))
        self.assertNotIn(".env", dumps(project))
        args = {"catalog": project["catalog"], "path": path.name, "first": 2, "last": 3}
        preview = action("/api/source", args)
        self.assertEqual(preview["lines"], 4)
        self.assertEqual(preview["text"], "     2\tclass Example:\n     3\t    pass")
        self.assertNotIn("secret", dumps(preview))
        self.assertNotIn(path, self.agent.files.seen)
        for override in (
            {"path": ".env"},
            {"first": True},
            {"last": 9},
            {"last": "4"},
            {"path": []},
            {"path": "../escape"},
            {"catalog": "wrong"},
        ):
            with self.assertRaises(KisoError):
                action("/api/source", {**args, **override})
        (self.root / ".gitignore").write_text("*.py\n")
        with self.assertRaises(KisoError):
            action("/api/source", args)
        self.assertEqual(self.agent.store.history(self.agent.sid), [])

    def test_search_is_limited_to_the_controlled_conversation(self):
        self.setup_control()
        self.agent.store.append(self.agent.sid, Message("user", "この話題は構文解析"))
        self.agent.store.append(self.sid, Message("user", "この話題は別の会話"))
        report = self.control.command("/search この話題")
        self.assertIn("構文解析", report)
        self.assertNotIn("別の会話", report)

    def test_single_file_confirmation_and_external_edit(self):
        self.setup_control()
        a = self.agent
        a.files.checkpoint = a.store.checkpoint(a.sid, "edit")
        for name in ("left file", "right"):
            a.files.edit("Write", {"file_path": name, "content": "new"})
        for answer in (False, True):
            self.ask('/undo-file "left file"')
            req = self.wait_request()
            self.assertIn("削除", req["reason"])
            self.assertIn("+new", req["content"])
            self.assertTrue((self.root / "left file").exists())
            self.control.action("/api/answer", {"id": req["id"], "answer": answer})
            self.done()
            self.assertEqual((self.root / "left file").exists(), not answer)
            self.assertTrue((self.root / "right").exists())
        self.ask("/undo-file right")
        req = self.wait_request()
        (self.root / "right").write_text("manual change")
        self.control.action("/api/answer", {"id": req["id"], "answer": True})
        events = self.done()
        self.assertTrue(any(e.get("is_error") and "External" in e["result"] for e in events))
        self.assertEqual((self.root / "right").read_text(), "manual change")

    def setup_control(self, script=()):
        cfg = Config.load(
            self.root, home=self.home, settings={"profiles": {"test": {"backend": "demo"}}}
        )
        self.backend = Script(list(script))
        self.agent = Agent(
            cfg, route=cfg.route(backend="demo"), provider=self.backend, store=self.db
        )
        self.control = Control(self.agent)
        self.agent.start()

    def tearDown(self):
        if hasattr(self, "control"):
            self.control.close()
        if hasattr(self, "agent"):
            self.agent.close()
        super().tearDown()

    def ask(self, prompt):
        self.control.action("/api/query", {"prompt": prompt})

    def done(self):
        self.control.thread.join(timeout=3)
        self.assertFalse(self.control.state()["busy"])
        return [e for _, e in self.control.events]

    def wait_request(self):
        with self.control.lock:
            self.assertTrue(self.control.lock.wait_for(lambda: self.control.pending, timeout=3))
            return self.control.state()["pending"][0]

    def test_transactions(self):
        self.setup_control(
            [Reply(calls=[Call("Write", {"file_path": "notes", "content": "important"})]), "done"]
        )
        path = self.root / "notes"
        self.ask("write")
        pending = self.wait_request()
        self.assertIn("+important", pending["content"])
        self.assertFalse(path.exists())
        with self.assertRaisesRegex(KisoError, "busy"):
            self.ask("second")
        with self.assertRaisesRegex(KisoError, "busy"):
            self.control.action("/api/changes", {})
        with self.assertRaisesRegex(KisoError, "matching"):
            self.control.action("/api/answer", {"id": "invalid", "answer": True})
        with self.assertRaisesRegex(KisoError, "boolean"):
            self.control.action("/api/answer", {"id": pending["id"], "answer": "true"})
        self.control.action("/api/answer", {"id": pending["id"], "answer": True})
        events = self.done()
        self.assertEqual(path.read_text(), "important")
        patch = self.control.action("/api/changes", {"scope": "session"})["files"][0]
        self.assertEqual(patch["added"], 1)
        self.assertIn("+important", patch["diff"])
        self.assertIn("tool_progress", [e["type"] for e in events])
        with self.assertRaisesRegex(KisoError, "matching"):
            self.control.action("/api/answer", {"id": pending["id"], "answer": True})
        self.ask("/undo")
        pending = self.wait_request()
        self.assertEqual(pending["name"], "Rewind")
        self.control.action("/api/answer", {"id": pending["id"], "answer": False})
        self.done()
        self.assertTrue(path.is_file())
        self.ask("/rewind")
        self.done()
        cp = self.db.checkpoints(self.agent.sid)[0]["idx"]
        self.ask(f"/rewind {cp} both")
        pending = self.wait_request()
        self.control.action("/api/answer", {"id": pending["id"], "answer": True})
        events = self.done()
        self.assertEqual(events[0]["type"], "reset")
        self.assertFalse(path.exists())
        self.assertFalse(self.db.history(self.agent.sid))
        self.assertEqual(self.control.action("/api/changes", {})["files"], [])

    def test_interrupt_and_multi_choice(self):
        q = {
            "header": "pick",
            "question": "Pick",
            "multiSelect": True,
            "options": [{"label": "a"}, {"label": "b"}],
        }
        request = Reply(calls=[Call("AskUserQuestion", {"questions": [q]})])
        self.setup_control([request, "end", request])
        self.ask("options")
        item = self.wait_request()
        self.assertEqual(item["kind"], "question")
        with self.assertRaisesRegex(KisoError, "object"):
            self.control.action("/api/answer", {"id": item["id"], "answer": True})
        self.control.action("/api/answer", {"id": item["id"], "answer": {"pick": ["a", "b"]}})
        self.done()
        last = self.backend.requests[-1].messages[-1]
        self.assertEqual(json.loads(last.text)["answers"]["pick"], ["a", "b"])
        self.ask("repeat")
        self.wait_request()
        self.control.action("/api/interrupt", {})
        self.done()
        self.assertEqual(self.control.state()["pending"], [])
        self.assertTrue(self.agent.cancel.is_set())
        self.assertEqual(len(self.backend.requests), 3)

    def test_commands_and_limits(self):
        self.setup_control(["context", "recap", "aside"])
        self.ask("start")
        self.done()
        for cmd in (
            "/plan",
            "/status",
            "/mode default",
            "/models",
            "/usage",
            "/help",
            "/recap",
            "/btw ?",
            "/compact",
        ):
            self.ask(cmd)
            last = self.done()[-2]
            self.assertEqual(last.get("subtype"), "local_command_output", last)
        self.assertEqual(len(self.backend.requests), 3)
        self.assertIn("summary", self.db.history(self.agent.sid)[0].text)
        for cmd in (
            "/login should-never-be-sent",
            "/nope",
            "/model unknown",
            "/mode bypassPermissions",
            "/rewind typo",
            "/rewind 2 typo",
        ):
            self.ask(cmd)
            self.assertTrue(self.done()[-2]["is_error"])
        self.assertEqual(len(self.backend.requests), 3)
        for uri, obj in (
            ("/api/mode", {"mode": "bypassPermissions"}),
            ("/api/model", {"profile": "bogus"}),
            ("/api/query", {"prompt": "   "}),
            ("/api/not-an-api", {}),
        ):
            with self.assertRaises(KisoError):
                self.control.action(uri, obj)
        self.control.action("/api/mode", {"mode": "plan"})
        self.assertEqual(self.control.state()["mode"], "plan")
        self.agent.options.disable_slash = True
        self.control.action("/api/model", {"profile": "test"})
        self.done()
        self.assertEqual(self.control.state()["model"], "test:demo")
        self.control.close()
        with self.assertRaises(KisoError):
            self.ask("late")

    def test_model_list_is_opt_in_current_and_literal(self):
        self.setup_control()
        self.assertFalse(self.control.state()["can_list_models"])
        with self.assertRaises(KisoError):
            self.control.action("/api/models", {})
        route = self.agent.config.route(backend="ollama", base_url="http://127.0.0.1:11434")
        self.agent.switch_provider(route)
        catalog = {"active": route.name, "models": [{"id": "openai:tiny"}], "truncated": False}
        with patch("kiso.server.list_models", return_value=catalog) as get:
            self.assertTrue(self.control.state()["can_list_models"])
            get.assert_not_called()
            listing = self.control.action("/api/models", {})
            current = self.control.action("/api/models", {})
            self.assertNotEqual(listing["catalog"], current["catalog"])

        def select(key, model):
            self.control.action("/api/select-model", {"catalog": key, "model_id": model})

        with self.assertRaises(KisoError):
            select(listing["catalog"], "openai:tiny")
        with self.assertRaises(KisoError):
            select(current["catalog"], "not-in-list")
        select(current["catalog"], "openai:tiny")
        self.done()
        self.assertEqual(self.agent.engine.route.name, "ollama:openai:tiny")
        self.assertEqual(self.agent.engine.route.base, route.base)
        with self.assertRaises(KisoError):
            select(current["catalog"], "openai:tiny")
        with patch("kiso.server.list_models", return_value=catalog):
            latest = self.control.action("/api/models", {})
        self.agent.switch_model(backend="test")
        with self.assertRaises(KisoError):
            select(latest["catalog"], "openai:tiny")

    def test_list_models_does_not_lock_live_session(self):
        self.setup_control()
        self.agent.switch_model(backend="openai")

        def change(route):
            self.agent.switch_model(backend="test")
            return {"active": route.name, "models": [], "truncated": False}

        with (
            patch("kiso.server.list_models", side_effect=change),
            self.assertRaisesRegex(KisoError, "changed"),
        ):
            self.control.action("/api/models", {})
        self.assertFalse(self.control.listing)
        self.assertIsNone(self.control.catalog)

    def test_inline_images_are_retained_only_in_history_not_panel_events(self):
        self.setup_control(["received"])
        data = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        image = {"mime": "image/png", "data": data}
        self.control.action("/api/query", {"prompt": "", "media": [image]})
        events = self.done()
        self.assertNotIn(data, dumps(events))
        self.assertIn("[image]", dumps(events))
        media = [Media("image/png", data)]
        self.assertEqual(self.backend.requests[0].messages[-1].media, media)
        self.assertEqual(self.db.history(self.agent.sid)[0].media, media)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_invalid_inline_images_and_target_change_are_rejected_early(self):
        self.setup_control(["not reached"])
        image = {"mime": "image/png", "data": base64.b64encode(b"\x89PNG\r\n\x1a\n0000").decode()}
        for item in (
            {"media": [image] * 5},
            {"media": "bogus"},
            {"media": [{"path": "/private/file"}]},
            {"media": [dict(image, data="not base64")]},
            {"media": [dict(image, mime="text/html")]},
            {"media": [dict(image, mime="image/jpeg")]},
            {"media": [dict(image, data=base64.b64encode(b"%PDF-1.0 example").decode())]},
            {"media": [image], "prompt": "/mode plan"},
            {"media": [image], "model": "other:somewhere"},
        ):
            with self.subTest(item=item), self.assertRaises(KisoError):
                self.control.action("/api/query", {"prompt": "check", **item})
        with patch("kiso.server.MAX_MEDIA", 20), self.assertRaises(KisoError):
            self.control.action("/api/query", {"prompt": "check", "media": [image] * 2})
        self.assertFalse(self.control.state()["busy"])
        self.assertFalse(self.backend.requests)

    def test_panel_keeps_the_original_draft_and_hides_expanded_attachments(self):
        self.setup_control(["received"])
        (self.root / "example.txt").write_text("only for the model")
        self.ask("読んで @example.txt")
        events = self.done()
        self.assertIn("only for the model", self.backend.requests[0].messages[-1].text)
        self.assertNotIn("only for the model", dumps(events))
        self.assertIn("読んで @example.txt", dumps(events))
        self.control.events.clear()
        self.control.history()
        session = dumps(list(self.control.events))
        self.assertNotIn("only for the model", session)
        self.assertIn("読んで @example.txt", session)

    def test_history_and_stream_buffer(self):
        self.setup_control()
        self.agent._append(Message("user", "begin", media=[Media("image/png", "not-for-panel")]))
        self.agent._append(
            Message(
                "assistant", calls=[Call("Write", {"file_path": "a", "content": "not-for-panel"})]
            )
        )
        self.agent._append(Message("tool", "not-for-panel"))
        self.control = Control(self.agent)
        for _ in range(2100):
            self.control.record({"type": "stream_event", "event": {"delta": {"text": "x"}}})
        self.assertEqual(len(self.control.deltas), 1500)
        self.agent._append(Message("assistant", "end"))
        events = self.control.since(0)
        self.assertEqual(len(events), 3)
        self.assertNotIn("not-for-panel", dumps(events))
        self.assertIn("begin", dumps(events))
        self.assertIn("Write", dumps(events))
        self.assertEqual(len(self.control.deltas), 0)

    def test_http_actions(self):
        self.setup_control(["ok"])
        with self.assertRaises(KisoError):
            create_server(self.agent, -1)
        try:
            http = create_server(self.agent)
        except PermissionError:
            self.skipTest("local networking unavailable")
        self.control = http.control
        with http:
            thread = threading.Thread(target=http.serve_forever, args=(0.02,), daemon=True)
            thread.start()
            try:

                def request(path, data=None, expected=200, mime="application/json", origin=None):
                    headers = {
                        "Authorization": "Bearer " + self.control.token,
                        "Content-Type": mime,
                    }
                    if origin:
                        headers["Origin"] = origin
                    client = http_client("127.0.0.1", http.server_port, timeout=4)
                    try:
                        client.request(
                            "GET" if data is None else "POST", "/api/" + path, data, headers
                        )
                        with client.getresponse() as response:
                            obj = json.loads(response.read())
                            self.assertEqual(response.status, expected, obj)
                            self.assertEqual(response.headers["Cache-Control"], "no-store")
                            return obj
                    finally:
                        client.close()

                request("events?after=x", expected=400)
                request("unknown", expected=404)
                request("query", "{}", 400, mime="text/plain")
                request("query", "[]", 400)
                request("query", "{", 400)
                request("query", "{}", 400)
                request("query", "{}", 403, origin="https://elsewhere.test")
                request("query", dumps({"prompt": "hello"}))
                self.done()
                self.assertIn("ok", dumps(request("events?after=0")["events"]))
                self.assertEqual(request("state")["model"], "demo:demo")
            finally:
                http.shutdown()
                thread.join(1)


http_client = http.client.HTTPConnection
