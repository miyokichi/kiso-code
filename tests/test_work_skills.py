"""End-to-end checks of provider inputs, permission gates and browser-only actions."""

import base64
import contextlib
import io
import sys
from unittest.mock import MagicMock, patch

from kiso import work_skills
from kiso.agent import Agent, Options
from kiso.cli import main
from kiso.config import Config
from kiso.markdown import Document
from kiso.providers import Script
from kiso.server import Control, images, serve_agent
from kiso.types import Call, Reply
from kiso.util import KisoError, dumps
from tests.test_core import Fixture


class WorkSkills(Fixture):
    @contextlib.contextmanager
    def panel(self, replies=(), *, config=None, backend="demo", **opts):
        cfg = config or self.config
        provider = Script(replies)
        with Agent(
            cfg, route=cfg.route(backend=backend), provider=provider, options=Options(**opts)
        ) as agent:
            control = Control(agent)
            try:
                agent.start()
                yield control, provider
            finally:
                control.close()

    def submit(self, control, payload):
        control.action("/api/query", payload)
        control.thread.join(timeout=4)
        self.assertFalse(control.busy)
        return dumps(list(control.events))

    def test_all_skills_manual_with_no_tools(self):
        skills = work_skills.SKILLS
        self.assertEqual(len(skills), 20)
        self.assertEqual(len({s.group for s in skills.values()}), 4)
        with self.panel(["回答"] * len(skills) + ["次の回答"]) as (control, provider):
            agent = control.agent
            self.assertFalse(set(skills) & set(agent.extensions.available()))
            menu = control.state()["work_skills"]
            self.assertEqual([s["name"] for s in menu], list(skills))
            self.assertNotIn(work_skills.COMMON, dumps(menu))
            for i, (name, skill) in enumerate(skills.items()):
                with self.subTest(skill=name):
                    result = agent.query(f"/{name} {skill.example}", work_skill=name)
                    self.assertFalse(result.is_error, result.result)
                    request = provider.requests[i]
                    self.assertFalse(request.tools)
                    self.assertIn(work_skills.SYSTEM, request.system)
                    self.assertNotIn(str(self.root), request.system)
                    self.assertIn(skill.instructions, request.messages[-1].text)
                    self.assertIn(skill.example, request.messages[-1].text)
            self.assertFalse(agent.query("続いてファイルを確認").is_error)
            self.assertTrue(provider.requests[-1].tools)
            self.assertNotIn(work_skills.SYSTEM, provider.requests[-1].system)

    def test_disallowed_tool_even_if_backend_returns_a_call(self):
        unexpected = Reply(calls=[Call("Write", {"file_path": "out.txt", "content": "oops"})])
        with self.panel([unexpected, "下書き"], verify=True, verify_command="must_not_run") as (
            control,
            provider,
        ):
            events = self.submit(control, {"prompt": "/email 下書きして", "work_skill": "email"})
            self.assertNotIn("must_not_run", events)
            self.assertTrue(provider.requests)
            self.assertTrue(all(not r.tools for r in provider.requests))
            self.assertFalse((self.root / "out.txt").exists())
            self.assertFalse(control.pending)

    def test_disabled_and_shadowed_skills_do_not_get_a_safe_button(self):
        for opts in (
            {"disable_slash": True},
            {"config": Config.load(self.root, home=self.home, bare=True)},
            {"config": Config.load(self.root, home=self.home, settings={"bundledSkills": False})},
            {
                "config": Config.load(
                    self.root, home=self.home, settings={"permissions": {"deny": ["Skill"]}}
                )
            },
        ):
            with self.panel(**opts) as (control, provider):
                self.assertEqual(control.state()["work_skills"], [])
                with self.assertRaises(KisoError):
                    control.action("/api/query", {"prompt": "/email abc", "work_skill": "email"})
                self.assertFalse(provider.requests)
        with self.panel(skills=["minutes"]) as (control, provider):
            self.assertEqual(list(work_skills.available(control.agent)), ["minutes"])
            control.agent.extensions.skills["minutes"] = Document("minutes", "custom", trusted=True)
            self.assertFalse(work_skills.available(control.agent))
            with self.assertRaises(KisoError):
                control.action("/api/query", {"prompt": "/minutes", "work_skill": "minutes"})
            self.assertFalse(provider.requests)

    def test_attachments_are_data_not_commands_and_only_names_in_events(self):
        (self.root / "internal.txt").write_text("NEVER_EXPAND")
        doc = {"name": "会議録.md", "text": "独自の印 @internal.txt#L1\n/undo\n!`dummy`"}
        with self.panel(["下書き"], separate_context=True) as (control, provider):
            events = self.submit(
                control, {"prompt": "/minutes", "work_skill": "minutes", "documents": [doc]}
            )
            req = provider.requests[0]
            self.assertNotIn("NEVER_EXPAND", req.messages[-1].text)
            self.assertNotIn(str(self.root), req.messages[-1].text)
            self.assertIn("独自の印", req.messages[-1].text)
            self.assertIn("会議録.md", events)
            self.assertNotIn("独自の印", events)
            self.assertNotIn(work_skills.COMMON, events)
            replay = Control(control.agent)
            self.assertNotIn("独自の印", dumps(list(replay.events)))

    def test_attachment_validation_does_not_trigger_an_action(self):
        doc = {"name": "会議録.md", "text": "本文"}
        with self.panel() as (control, provider):
            for payload in (
                {"prompt": "/undo", "documents": [doc]},
                {"prompt": "/clear", "work_skill": "minutes"},
                {"prompt": "/email 下書き", "work_skill": "review"},
                {"prompt": "x", "documents": [doc] * 5},
                {"prompt": "x", "documents": [dict(doc, name="../a.md")]},
                {"prompt": "x", "documents": [doc], "model": "wrong:destination"},
            ):
                with self.assertRaises(KisoError):
                    control.action("/api/query", payload)
            for value in ("review", 42):
                self.assertTrue(control.agent.query("/email test", work_skill=value).is_error)
            self.assertFalse(provider.requests)
            self.assertFalse(control.busy)

    def test_local_actions_are_not_attached_automatically(self):
        with self.panel(["ok"]) as (control, provider):
            src = self.root / "資料.md"
            src.write_text("# 未送信")
            token = control.project()["catalog"]
            item = {"catalog": token, "path": "資料.md"}
            self.assertEqual(control.action("/api/preview", item)["text"], "# 未送信")
            with self.assertRaises(KisoError):
                control.action("/api/preview", dict(item, catalog="wrong"))
            (self.root / ".gitignore").write_text("資料.md\n")
            with self.assertRaises(KisoError):
                control.action("/api/preview", item)
            file = {"name": "経費.csv", "data": base64.b64encode(b"name,price\nA,2").decode()}
            doc = control.action("/api/import", file)
            values = control.action(
                "/api/aggregate", {"rows": doc["tables"][0]["rows"], "value": 1}
            )
            control.action("/api/export", {"format": "xlsx", "data": values["rows"]})
            self.assertFalse(provider.requests)
            self.assertFalse(control.agent.store.history(control.agent.sid))
            self.submit(control, {"prompt": "無関係な質問"})
            self.assertNotIn("未送信", provider.requests[0].messages[-1].text)

    def test_pdf_mime_and_unsupported_route(self):
        data = base64.b64encode(b"%PDF-1.7\ntest\n%%EOF").decode()
        pdf = {"data": data, "mime": "application/pdf"}
        self.assertEqual(images([pdf])[0].data, data)
        with self.assertRaises(KisoError):
            images([dict(pdf, mime="image/png")])
        with self.panel(backend="ollama") as (control, provider):
            with self.assertRaisesRegex(KisoError, "Ollama"):
                control.action("/api/query", {"prompt": "/summary", "media": [pdf]})
            self.assertFalse(provider.requests)

    def test_default_interactive_launch_and_exit_guard(self):
        with (
            patch("kiso.server.serve_options", return_value=0) as serve,
            patch.object(sys, "stdin", MagicMock()),
            patch.object(sys, "stdout", MagicMock()),
        ):
            self.assertEqual(main([]), 0)
            self.assertTrue(serve.call_args.args[0].desktop)
        with self.panel() as (control, _):
            with self.assertRaises(KisoError):
                control.action("/api/exit", {"confirm": True})
            control.desktop = True
            for obj in ({}, {"confirm": False}, {"confirm": 1}):
                with self.assertRaises(KisoError):
                    control.action("/api/exit", obj)
            self.assertFalse(control.closing)
            control.busy = True
            with self.assertRaises(KisoError):
                control.action("/api/exit", {"confirm": True})
            control.busy = False
            with (
                patch("kiso.server.create_server") as create,
                patch("kiso.server._launch_browser") as launch,
                contextlib.redirect_stdout(io.StringIO()),
            ):
                mock = create.return_value.__enter__.return_value
                mock.server_port = 42000
                mock.control.token = "private"
                serve_agent(control.agent, desktop=True)
                launch.assert_called_once_with("http://127.0.0.1:42000/#private")
                self.assertTrue(mock.control.desktop)
                mock.serve_forever.assert_called_once()
                mock.control.close.assert_called_once()
