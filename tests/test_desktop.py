"""Desktop lifecycle, session and file behavior, including non-Qt installations."""

from __future__ import annotations

import base64
import contextlib
import io
import json
import sqlite3
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace
from unittest.mock import patch

from kiso import desktop
from kiso.cli import main, parser
from kiso.desktop.documents import attachments, local_bytes, read_document, suggested
from kiso.desktop.runtime import (
    Preferences,
    Service,
    conversation,
    desktop_html,
    next_options,
    recent,
)
from kiso.panel import HTML
from kiso.types import Call, Message
from kiso.util import KisoError
from tests.test_core import Fixture


class Desktop(Fixture):
    def options(self, *args):
        return parser().parse_args(
            ["--desktop", "--demo", "--home", str(self.home), "--cwd", str(self.root), *args]
        )

    def test_optional_launch_and_browser_override(self):
        args = ["--demo", "--home", str(self.home), "--cwd", str(self.root)]
        with (
            patch("kiso.desktop.installed", return_value=True),
            patch("kiso.desktop.launch", return_value=0) as launch,
            patch("kiso.server.serve_agent") as browser,
        ):
            self.assertEqual(main([*args, "--desktop"]), 0)
            self.assertTrue(launch.call_args.args[0].desktop)
            browser.assert_not_called()
            self.assertEqual(main([*args, "--web"]), 0)
            launch.assert_called_once()
            self.assertTrue(browser.call_args.kwargs["desktop"])
        with (
            patch("kiso.desktop.installed", return_value=False),
            patch("kiso.server.serve_agent") as browser,
        ):
            self.assertEqual(main([*args, "--desktop"]), 0)
            browser.assert_called_once()
            with self.assertRaisesRegex(KisoError, "PySide6"):
                desktop.launch(self.options())
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(desktop.main(), 2)
            self.assertIn("uv sync", err.getvalue())

    def test_desktop_assets_only_in_desktop_panel(self):
        panel = desktop_html()
        self.assertNotIn("window.kisoDesktop =", HTML)
        self.assertEqual(panel.count("window.kisoDesktop ="), 1)
        self.assertLess(panel.index("window.kisoDesktop ="), panel.rindex("\npoll();"))
        self.assertIn("body #main", panel)
        self.assertIn("__NONCE__", panel)
        self.assertNotIn("qwebchannel", panel.lower())

    def test_new_conversation_resets_one_shot_options_and_trust(self):
        source = self.options(
            "--port",
            "12345",
            "--name",
            "initial",
            "--trust-project",
            "--allowedTools",
            "Write",
            "--add-dir",
            str(self.home),
            "--permission-mode",
            "acceptEdits",
            "--no-env-file",
            "--disallowedTools",
            "Bash",
            "--no-session-persistence",
        )
        source.session_id = self.sid
        source.allow_account_switch = source.dangerously_skip_permissions = True
        branch = next_options(source, resume=self.sid, fork=True)
        self.assertTrue(branch.fork_session)
        self.assertEqual(branch.resume, self.sid)
        self.assertFalse(branch.port or branch.session_id or branch.name)
        self.assertFalse(branch.allow_account_switch)
        next_tab = next_options(source, folder=self.home)
        self.assertFalse(next_tab.allow or next_tab.add_dir or next_tab.trust_project)
        self.assertFalse(next_tab.dangerously_skip_permissions)
        self.assertTrue(next_tab.no_env_file)
        self.assertEqual(next_tab.deny, source.deny)
        self.assertEqual(next_tab.permission_mode, "default")
        self.assertTrue(source.trust_project)
        self.assertEqual(source.allow, ["Write"])
        self.assertEqual(source.port, 12345)

    def test_history_is_scoped_and_transcript_omits_tool_payloads(self):
        agent = SimpleNamespace(store=self.db, config=self.config, sid=self.sid)
        self.db.new(self.home, name="other")
        self.db.new(self.root, name="worker", kind="agent")
        self.db.new(self.root)
        previous = self.db.new(self.root, name="Previous")
        self.db.append(self.sid, Message("user", "private expansion", display_text="初回の質問"))
        self.db.append(self.sid, Message("assistant", calls=[Call("Read", {"path": "internal"})]))
        self.db.append(self.sid, Message("tool", "raw tool result"))
        self.db.append(self.sid, Message("assistant", "最初の回答", native={"trace": "signature"}))
        self.db.append(self.sid, Message("user", "次の質問\n\nAttached file hidden contents"))
        rows = recent(agent)
        self.assertEqual({x["id"] for x in rows}, {self.sid, previous})
        self.assertIn("初回の質問", [r["title"] for r in rows])
        self.assertEqual(
            conversation(self.db, self.sid),
            "# 会話\n\n## ユーザー\n\n初回の質問\n\n## Kiso\n\n最初の回答\n\n## ユーザー\n\n次の質問\n",
        )
        original = self.db.rows

        def no_json(sql, *args):
            if "json_valid" in sql:
                raise sqlite3.OperationalError("no such function: json_valid")
            return original(sql, *args)

        with patch.object(self.db, "rows", no_json):
            self.assertEqual(len(recent(agent)), 2)

    def test_import_only_binds_lossless_text(self):
        path = self.root / "案内.md"
        for text, bom, br in (
            ("", False, "\n"),
            ("本文\n", False, "\n"),
            ("日本語\n", True, "\r\n"),
        ):
            content = text.replace("\n", br).encode("utf-8-sig" if bom else "utf-8")
            path.write_bytes(content)
            document, binding = read_document(path)
            self.assertEqual(document["text"], text)
            self.assertEqual(binding.encode(text), content)
            self.assertTrue(binding.unchanged())
        path.write_text("他のアプリが保存")
        self.assertFalse(binding.unchanged())
        for data in ("別の文字コード".encode("cp932"), "UTF16".encode("utf-16"), b"a\r\nb\n"):
            path.write_bytes(data)
            self.assertIsNone(read_document(path)[1])
        sheet = self.root / "sales.csv"
        sheet.write_bytes(b"month,count\nMay,9\n")
        doc, binding = read_document(sheet)
        self.assertEqual(doc["kind"], "table")
        self.assertIsNone(binding)
        self.assertIsNone(read_document(path)[1])

    def test_bounded_attachment_paths_and_suggestions(self):
        path = self.root / "報告書.txt"
        path.write_text("要点")
        (entry,) = attachments([path])
        self.assertEqual(entry["name"], path.name)
        self.assertEqual(base64.b64decode(entry["data"]).decode(), "要点")
        for count in (0, 5):
            with self.assertRaises(KisoError):
                attachments([path] * count)
        with self.assertRaises(KisoError):
            local_bytes(path, limit=2)
        secret = self.root / ".env"
        secret.write_text("private")
        with self.assertRaises(KisoError):
            local_bytes(secret)
        link = self.root / "copy.md"
        link.symlink_to(path)
        with self.assertRaises(KisoError):
            local_bytes(link)
        self.assertNotIn("/", suggested("../../ABC\n\u202e/DEF", ".pdf"))
        self.assertEqual(suggested("CON", ".md"), "Kiso-CON.md")

    def test_isolated_services_and_stale_session(self):
        options = self.options()
        prefs = Preferences()
        tabs = [Service(options, prefs), Service(next_options(options), prefs)]
        try:
            for tab in tabs:
                ready = threading.Event()
                tab.start(ready.set)
                self.assertTrue(ready.wait(10))
                self.assertFalse(tab.error)
                self.assertTrue(tab.url.startswith("http://127.0.0.1:"))
            a, b = tabs
            self.assertNotEqual(a.control.token, b.control.token)
            self.assertNotEqual(a.control.agent.sid, b.control.agent.sid)
            base, _, token = a.url.partition("#")
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(base, timeout=5) as response:
                body = response.read().decode()
                self.assertIn("window.kisoDesktop =", body)
                self.assertNotIn(token, body)
                self.assertNotIn("__NONCE__", body)
                self.assertIn("nonce-", response.headers["Content-Security-Policy"])
            with self.assertRaises(urllib.error.HTTPError) as err:
                opener.open(
                    urllib.request.Request(
                        base + "api/state", headers={"Authorization": "Bearer " + b.control.token}
                    ),
                    timeout=5,
                )
            self.assertIn(err.exception.code, (401, 403))
            err.exception.close()
            request = urllib.request.Request(
                base + "api/state", headers={"Authorization": "Bearer " + token}
            )
            with opener.open(request, timeout=5) as response:
                self.assertEqual(json.load(response)["session_id"], a.control.agent.sid)
            a.changed()
            self.assertFalse(a.stale)
            self.assertTrue(b.stale)
            for route in ("settings", "query", "model", "mode", "select-model", "models"):
                with self.assertRaisesRegex(KisoError, "再読み込み"):
                    b.control.action("/api/" + route, {})
            self.assertIsNotNone(b.control.action("/api/interrupt", {}))
        finally:
            for tab in tabs:
                tab.stop()
                if tab.thread:
                    tab.thread.join(10)
                    self.assertFalse(tab.thread.is_alive())
                    self.assertIsNone(tab.control)

    def test_early_stop(self):
        service = Service(self.options(), Preferences())
        service.stop()
        finished = threading.Event()
        service.start(finished.set)
        service.thread.join(8)
        self.assertTrue(finished.is_set())
        self.assertFalse(service.thread.is_alive())
        self.assertFalse(service.url)
        self.assertIsNone(service.control)
