import io
import json
import os
import random
import select
import subprocess
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from kiso import Agent, Call, Media, Message, Options
from kiso.cli import parser
from kiso.commands import Terminal
from kiso.io import Printer
from kiso.permissions import Rule
from kiso.tui import Editor, Question, Screen, Writer, fit, wrap
from kiso.util import KisoError

from .test_core import Fixture


class TestEditor(unittest.TestCase):
    def test_cjk(self):
        self.assertEqual(fit("Aあxyz", 3), "Aあ")
        self.assertEqual(fit("Aあxyz", 2), "A")
        self.assertEqual(wrap("日本語", 4, 2), (["日本", "語"], (1, 0)))
        self.assertEqual(wrap("A\u0300BCd", 3, 1), (["A\u0300BC", "d"], (0, 1)))
        self.assertEqual(wrap("12\n34", 2, 5), (["12", "34", ""], (2, 0)))

    def test_editing(self):
        e = Editor()
        for key in [
            "あ",
            "x",
            "y",
            "LEFT",
            "BACK",
            "1",
            "HOME",
            "a",
            "RIGHT",
            "DEL",
            "END",
            "BREAK",
            "Ｚ",
        ]:
            e.key(key)
        self.assertEqual(e.take(True), "aあy\nＺ")
        e.insert("next one")
        e.key("\x17")
        e.insert("two")
        self.assertEqual(e.take(True), "next two")
        e.insert("draft")
        e.key("UP")
        self.assertEqual(e.text, "next two")
        e.key("DOWN")
        self.assertEqual(e.text, "draft")
        e.set("あ")
        e.key("\x12")
        self.assertTrue(e.text.startswith("aあ"))
        e.key("\x15")
        self.assertEqual(e.text, "aあy\n")
        e.key("\x15")
        e.key("\x15")
        self.assertFalse(e.text)

    def test_multiline_movement_and_editing(self):
        e = Editor()
        e.set("日本語\nA\n123456")
        e.key("UP")
        self.assertEqual(e.cursor, 5)
        e.key("UP")
        self.assertEqual(e.cursor, 3)
        e.key("\x01")
        self.assertEqual(e.cursor, 0)
        e.key("\x05")
        self.assertEqual(e.cursor, 3)
        e.key("DOWN")
        e.key("DOWN")
        self.assertEqual(e.cursor, len(e.text))
        e.key("\x01")
        e.key("\x0b")
        self.assertEqual(e.text, "日本語\nA\n")
        e.key("\x1f")
        self.assertEqual(e.text, "日本語\nA\n123456")
        e.set("src/lib/a_name.py")
        e.key("WORD_BACK")
        self.assertEqual(e.text[e.cursor :], "py")
        e.key("CUT_BACK")
        self.assertEqual(e.text, "src/lib/a_py")
        e.key("CUT_NEXT")
        e.key("\x19")
        self.assertEqual(e.text, "src/lib/a_py")
        e.key("YANK_PREVIOUS")
        self.assertEqual(e.text, "src/lib/a_name.")
        e.key("HOME")
        e.key("WORD_NEXT")
        self.assertEqual(e.cursor, 3)

    def test_vertical_motion_on_wrapped_unicode(self):
        randomizer = random.Random(21)
        for _ in range(1200):
            draft = "".join(randomizer.choices("ab日本語\n\n\u0301", k=randomizer.randint(1, 28)))
            cursor = randomizer.randint(0, len(draft))
            size = randomizer.randint(2, 10)
            lines, (line, _) = wrap(draft, size, cursor)
            for key, step in (("UP", -1), ("DOWN", 1)):
                if 0 <= line + step < len(lines):
                    editor = Editor(draft, cursor)
                    editor.key(key, size)
                    self.assertEqual(
                        wrap(draft, size, editor.cursor)[1][0],
                        line + step,
                        (draft, cursor, size, key),
                    )

    def test_bounded_input_history(self):
        e = Editor()
        for _ in range(90):
            e.insert("あ" * 3000)
        self.assertEqual(len(e.text), 200000)
        self.assertLessEqual(sum(len(value) for value, _ in e.edits), 1000000)
        e.discard()
        self.assertFalse(e.text)
        e.key("\x1f")
        self.assertEqual(len(e.text), 200000)
        e.take(True)
        self.assertFalse(e.edits)


class RendererTest(Fixture):
    def session(self):
        p = Printer(interactive=True, partial=True, stream=io.StringIO())
        a = Agent(
            self.config,
            store=self.db,
            route=self.config.route(backend="demo"),
            options=Options(interactive=True),
            emit=p,
            approve=p.approve,
            ask=p.ask,
        )
        self.addCleanup(a.close)
        a.start()
        t = Terminal(a, p, parser().parse_args(["--tui", "fullscreen"]))
        screen = Screen(t)
        p.stream, p.stderr = Writer(screen.events, 0), Writer(screen.events, 2)
        t.dialog = screen.confirm
        a.ask, a.approve = screen.ask, screen.approve
        return screen

    def test_commands_and_queue(self):
        s = self.session()
        s.editor.insert("/scroll-sp")
        s.handle("\t")
        self.assertEqual(s.editor.text, "/scroll-speed ")
        s.editor.insert("8")
        s.handle("\n")
        s.handle("BACKTAB")
        s.editor.insert("test")
        s.handle("\r")
        s.pending.append("/model demo:changed")
        s.pending.append("/exit")
        for _ in range(10):
            s.drain()
            if s.thread:
                s.thread.join(1)
            if s.exiting:
                break
        self.assertTrue(s.exiting)
        self.assertEqual(s.agent.engine.route.model, "changed")
        self.assertEqual(s.session.scroll_speed, 8)
        self.assertEqual(s.agent.policy.mode, "acceptEdits")
        self.assertIn("offline demo", " ".join(line for _, line in s.lines))
        s.handle("WHEELUP")
        self.assertEqual(s.scroll, 8)
        self.assertTrue(s.history(16, 5))
        s.handle("PGDOWN")
        s.handle("\x0c")
        self.assertEqual(s.scroll, 0)
        with self.assertRaises(KisoError):
            s.session.execute("/scroll-speed 90")
        self.assertIn("Enter", s.session.execute("/keybindings"))
        self.assertEqual(s.session.execute("/tui default"), "classic")

    def test_palette_edits_drafts_without_sending(self):
        s = self.session()
        s.editor.insert("この関数")
        s.handle("F2")
        self.assertEqual(s.picker.mode, "palette")
        for key in "refactor":
            s.handle(key)
        s.handle("ENTER")
        self.assertEqual(s.editor.text, "/refactor この関数")
        self.assertFalse(s.pending)
        s.handle("\x1f")
        self.assertEqual(s.editor.text, "この関数")
        s.editor.set("/")
        s.handle("\t")
        for key in "検証":
            s.handle(key)
        self.assertIn("/verify", [row.key for row in s.picker.matches])
        s.handle("ESC")
        s.handle("F4")
        self.assertEqual(s.picker.mode, "checks")
        s.handle("DOWN")
        s.handle("ENTER")
        self.assertEqual(s.editor.text, "/verify --fix ")
        self.assertFalse(s.pending)
        s.handle("F3")
        self.assertEqual(s.picker.mode, "compare")
        s.handle("ESC")
        self.assertEqual(s.editor.text, "/verify --fix ")
        s.handle("F2")
        s.handle("ENTER")
        self.assertIn("退避", s.picker.note)
        s.handle("ESC")
        self.assertEqual(s.editor.text, "/verify --fix ")
        s.agent.options.disable_slash = True
        s.handle("F2")
        self.assertIsNone(s.picker)

    def test_running_tool_and_check_metrics(self):
        s = self.session()
        s.session.p.progress = s.progress
        s.agent.engine.last_prompt = 64000
        s.agent.options.max_budget = 1
        info = s.metrics(100)
        self.assertIn("64,000", info)
        self.assertIn("/$1", info)
        for status in ("started", "completed"):
            s.session.p(
                {"type": "tool_progress", "status": status, "tool_name": "Read", "tool_use_id": "r"}
            )
            s.drain()
            self.assertEqual(s.tools, {"r": "Read"} if status == "started" else {})
        s.session.p({"type": "system", "subtype": "verification", "attempt": 1, "status": "passed"})
        s.drain()
        self.assertIn("検証 成功", s.metrics(80))
        s.agent.store.update(s.agent.sid, verification={"status": "passed", "stale": True})
        s.load_check()
        self.assertIn("再実行を推奨", s.metrics(80))
        s.questions.append(Question("permission", ""))
        s.handle("F4")
        self.assertIsNone(s.picker)
        self.assertEqual(s.questions[0].editor.text, "")

    def test_dialog_isolated(self):
        s = self.session()
        s.editor.insert("do not send")
        for text, expected in (("", False), ("y", True), ("no", False)):
            q = Question("confirm", "edit")
            s.questions.append(q)
            for key in text + "\n":
                s.handle(key)
            self.assertEqual(q.reply.get_nowait(), expected)
            self.assertEqual(s.editor.text, "do not send")
        s.wait = lambda q: "1,other"
        value = s.ask([{"question": "pick", "options": [{"label": "first"}], "multiSelect": True}])
        self.assertEqual(value, {"pick": ["first", "other"]})
        s.handle("ESC")
        self.assertFalse(s.editor.text)

    def test_literal_path_completion_and_attachment(self):
        screen = self.session()
        folder = self.root / "日本 語"
        folder.mkdir()
        (folder / "見本[1].txt").write_text("attached example")
        screen.editor.insert("説明して @日")
        screen.handle("\t")
        self.assertEqual(screen.editor.text, '説明して @"日本 語/')
        screen.editor.insert("見本[")
        screen.handle("\t")
        self.assertEqual(screen.editor.text, '説明して @"日本 語/見本[1].txt"')
        screen.handle("ENTER")
        screen.drain()
        self.finish(screen)
        self.assertIn("attached example", screen.agent.store.history(screen.agent.sid)[0].text)
        (self.root / "item").write_text("data")
        self.assertEqual(screen.session.completions("@./it"), ["@./item"])
        self.assertEqual(screen.session.completions(f"@{self.root}/it"), [f"@{self.root}/item"])
        self.assertFalse(screen.session.completions("@**"))
        self.assertFalse(screen.session.completions("@**/it"))

    def test_completion_skips_unreadable_directories_before_listing(self):
        screen = self.session()
        blocked = self.root / "blocked"
        blocked.mkdir()
        (blocked / "hidden").touch()
        (self.root / ".env").touch()
        (self.root / "ordinary").touch()
        screen.agent.policy.rules["deny"].append(Rule.parse("Read(blocked/**)"))
        self.assertEqual(screen.session.completions("@"), ["@ordinary"])
        with patch("kiso.commands.os.scandir", side_effect=AssertionError("unexpected scan")):
            for path in ("@blocked/", f"@{self.home}/", "@../", "@.git/"):
                self.assertEqual(screen.session.completions(path), [])
        screen.agent.options.disable_slash = True
        self.assertEqual(screen.session.completions("/mod"), [])
        screen.handle("BACKTAB")
        self.assertFalse(screen.pending)

    def test_readline_completion_scans_once(self):
        session = self.session().session
        for item in ("one", "two", "three"):
            (self.root / item).touch()
        with patch("kiso.commands.os.scandir", wraps=os.scandir) as scan:
            self.assertEqual(
                [session._completion("@", i) for i in range(4)], ["@one", "@three", "@two", None]
            )
            self.assertEqual(scan.call_count, 1)

    def test_live_custom_keys_cannot_change_approval_input(self):
        s = self.session()
        keyfile = self.home / "keybindings.json"
        keyfile.write_text(
            json.dumps(
                {
                    "bindings": [
                        {
                            "context": "Global",
                            "bindings": {
                                "a": "chat:submit",
                                "ctrl+f": "chat:modelPicker",
                                "enter": "chat:imagePaste",
                            },
                        }
                    ]
                }
            )
        )
        s.keymap.checked = 0
        s.drain()
        self.assertIn("ctrl+f", s.session.execute("/keybindings"))
        s.handle("\x06")
        self.assertEqual(s.picker.mode, "models")
        s.handle("ESC")
        q = Question("Confirm", "Write")
        s.questions.append(q)
        with patch("kiso.tui.clipboard_image") as clipboard:
            s.handle("a")
            self.assertTrue(q.reply.empty())
            self.assertEqual(q.editor.text, "a")
            s.handle("ENTER")
            self.assertFalse(q.reply.get_nowait())
            clipboard.assert_not_called()
        self.assertFalse(s.pending)

    def test_stash_and_control_shortcuts(self):
        s = self.session()
        s.editor.insert("一時的な下書き")
        s.handle("LEFT")
        old = s.editor.cursor
        s.handle("\x13")
        self.assertFalse(s.editor.text)
        s.editor.insert("other")
        s.handle("\x13")
        self.assertEqual((s.editor.text, s.editor.cursor), ("一時的な下書き", old))
        s.handle("\x03")
        s.handle("\x1f")
        self.assertEqual(s.editor.text, "一時的な下書き")
        s.handle("\x18")
        s.handle("=")
        s.drain()
        self.finish(s)
        self.assertEqual(s.agent.options.effort, "high")
        s.handle("EFFORT_DOWN")
        s.drain()
        self.finish(s)
        self.assertEqual(s.agent.options.effort, "medium")

    def test_diff_picker_shows_changes_and_keeps_the_draft(self):
        s = self.session()
        a = s.agent
        s.editor.insert("draft")
        a.files.checkpoint = a.store.checkpoint(a.sid, "sample text")
        a.files.edit("Write", {"file_path": "example.txt", "content": "hello\n"})
        for target in ("会話", "sample"):
            s.pending.append("/diff")
            s.drain()
            for char in target:
                s.handle(char)
            s.handle("ENTER")
            self.finish(s)
            self.assertEqual(s.picker.mode, "files")
            self.assertEqual(s.picker.current.label, "example.txt")
            s.handle("ENTER")
            self.assertIn("+hello", s.detail)
            s.handle("ESC")
            s.handle("ESC")
            self.assertEqual(s.picker.mode, "compare")
            s.handle("ESC")
        self.assertEqual(s.editor.text, "draft")

    def test_rewind_picker_requires_separate_confirmation(self):
        s = self.session()
        a = s.agent
        s.session.execute("new task")
        original = a.store.history(a.sid)
        self.assertTrue(original)
        s.handle("ESC")
        s.handle("ESC")
        self.assertEqual(s.picker.mode, "checkpoints")
        s.handle("ENTER")
        self.assertEqual(s.picker.mode, "scope")
        s.handle("ENTER")
        self.assertFalse(s.picker)
        self.assertEqual(a.store.history(a.sid), original)
        for key, expected in (("", original), ("y", [])):
            s.pending.append("/rewind")
            s.drain()
            s.handle("ENTER")
            s.handle("DOWN")
            s.handle("DOWN")
            s.handle("ENTER")
            deadline = time.monotonic() + 2
            while not s.questions and time.monotonic() < deadline:
                s.drain()
                time.sleep(0.005)
            self.assertTrue(s.questions)
            self.assertTrue(s.questions[0].yes_no)
            if key:
                s.handle(key)
            s.handle("ENTER")
            self.finish(s)
            self.assertEqual(a.store.history(a.sid), expected)

    def test_project_picker_inserts_reference_at_cursor_and_undo_keeps_draft(self):
        s = self.session()
        (self.root / "my file.py").write_text("def resolve():\n    return 1\n")
        s.editor.insert("先頭 末尾")
        s.editor.cursor = 2
        s.handle("F5")
        for char in "file ":
            s.handle(char)
        self.finish(s)
        self.assertEqual(s.picker.mode, "project")
        for char in "res":
            s.handle(char)
        self.assertEqual(len(s.picker.matches), 1)
        s.handle("\t")
        self.assertIn("return 1", s.detail)
        self.assertFalse(s.agent.files.seen)
        s.handle("ENTER")
        self.assertIsNone(s.detail)
        self.assertEqual(s.editor.text, '先頭 @"my file.py"#L1-L2 末尾')
        s.handle("\x1f")
        self.assertEqual(s.editor.text, "先頭 末尾")
        s.pending.append("/map resolve")
        s.drain()
        self.finish(s)
        self.assertEqual(s.picker.current.label, "resolve")
        s.handle("ESC")
        self.assertFalse(s.agent.store.history(s.agent.sid))

    def test_session_lookup_and_resume_by_original_phrase(self):
        s = self.session()
        sid = self.db.new(self.root, "過去の会話")
        self.db.append(sid, Message("assistant", "以前に日本語の提案がありました。"))
        s.pending.append("/search 提案 日本")
        s.drain()
        self.finish(s)
        self.assertIn("以前", s.picker.current.label)
        self.assertEqual(s.picker.current.key, sid)
        s.handle("ENTER")
        self.finish(s)
        self.assertEqual(s.agent.sid, sid)

    def test_one_file_from_session_diff_needs_confirmation(self):
        s = self.session()
        a = s.agent
        s.editor.insert("保存する下書き")
        a.files.checkpoint = a.store.checkpoint(a.sid, "several")
        for name in ("first file", "other"):
            a.files.edit("Write", {"file_path": name, "content": "sample"})
        for approve in (False, True):
            s.handle("F3")
            s.handle("ENTER")
            self.finish(s)
            s.handle("ENTER")
            self.assertIn("first file", s.detail)
            s.handle("u")
            deadline = time.monotonic() + 2
            while not s.questions and time.monotonic() < deadline:
                s.drain()
                time.sleep(0.005)
            self.assertTrue(s.questions)
            self.assertIn("削除", s.questions[0].detail)
            self.assertTrue((self.root / "first file").exists())
            if approve:
                s.handle("y")
            s.handle("ENTER")
            self.finish(s)
            self.assertEqual((self.root / "first file").exists(), not approve)
            self.assertTrue((self.root / "other").exists())
        self.assertEqual(s.editor.text, "保存する下書き")

    def test_image_is_attached_only_on_submit(self):
        s = self.session()
        image = Media("image/png", "aW1hZ2U=")
        with patch("kiso.tui.clipboard_image", return_value=image) as clipboard:
            s.questions.append(Question("approve", ""))
            s.handle("\x16")
            clipboard.assert_not_called()
            s.handle("ENTER")
            s.handle("\x16")
            s.handle("\x13")
            self.assertEqual(s.editor.media, [])
            s.handle("\x13")
            self.assertEqual(s.editor.media, [image])
            s.handle("\x18")
            s.handle("BACK")
            self.assertFalse(s.editor.media)
            s.handle("PASTE_IMAGE")
            self.assertFalse(s.agent.store.history(s.agent.sid))
            s.editor.insert("!echo forbidden")
            s.handle("ENTER")
            self.assertEqual(s.editor.media, [image])
            self.assertFalse(s.thread)
            s.editor.set("写真")
            s.handle("ENTER")
            self.finish(s)
            user = s.agent.store.history(s.agent.sid)[0]
            self.assertEqual((user.text, user.media), ("写真", [image]))
            self.assertFalse(s.editor.media)
            self.assertFalse(s.pending)

    def finish(self, s):
        if s.thread:
            s.thread.join(2)
            self.assertFalse(s.thread.is_alive())
        s.drain()

    def test_local_picker_preserves_draft_and_skips_hidden_profiles(self):
        s = self.session()
        s.agent.config.data.update(
            profiles={
                "studio": {"backend": "demo", "model": "draft"},
                "internal": {"backend": "openai", "model": "private"},
            },
            models={"code": "demo:fast"},
            deniedModels=["private"],
        )
        s.editor.insert("下書き")
        with patch("kiso.picker.inventory", side_effect=AssertionError):
            s.handle("MODELS")
            self.assertNotIn("internal", [i.key for i in s.picker.items])
            for k in "studio":
                s.handle(k)
            self.assertEqual(s.picker.current.key, "studio")
            s.handle("ENTER")
            self.finish(s)
            self.assertEqual(s.agent.engine.route.name, "studio:draft")
            self.assertEqual(s.editor.text, "下書き")
            s.handle("MODELS")
            s.handle("DOWN")
            s.handle("PGDOWN")
            s.handle("PGUP")
            for k in "code":
                s.handle(k)
            s.handle("ENTER")
            self.finish(s)
            self.assertEqual(s.agent.engine.route.name, "demo:fast")
            self.assertFalse(s.agent.store.history(s.agent.sid))

    def test_remote_picker_rejects_stale_selection_and_honors_literal_ids(self):
        s = self.session()
        a = s.agent
        a.config.data["profiles"] = {
            "desk": {"backend": "openai", "model": "small", "baseUrl": "http://localhost:9001/v1"}
        }
        a.switch_model(backend="desk")
        rows = {
            "data": [{"id": "ollama:other"}, {"id": "desk"}, {"id": "/login"}, {"id": "\x1bbad"}]
        }
        with patch("kiso.providers.discovery._get", return_value=rows) as contact:
            s.handle("MODELS")
            contact.assert_not_called()
            s.handle("\x0c")
            self.finish(s)
            contact.assert_called_once()
            self.assertEqual(s.picker.mode, "catalog")
            self.assertEqual(len(s.picker.items), 3)
            selection = s.picker.selection()
            s.handle("ENTER")
            self.finish(s)
            self.assertEqual(a.engine.route.name, "desk:ollama:other")
            self.assertEqual(a.engine.route.base, "http://localhost:9001/v1")
            with self.assertRaisesRegex(KisoError, "開き直し"):
                selection.perform(s.session)
            s.handle("MODELS")
            s.handle("DOWN")
            s.handle("ENTER")
            self.finish(s)
            s.handle("DOWN")
            s.handle("DOWN")
            s.handle("ENTER")
            self.finish(s)
            self.assertEqual(a.engine.route.model, "/login")
            self.assertFalse(a.store.history(a.sid))
        with patch("kiso.picker.inventory", side_effect=KisoError("ignored")):
            s.handle("MODELS")
            s.handle("\x0c")
            self.finish(s)
            self.assertIn("ignored", s.picker.note)
            s.handle("ESC")
            self.assertIsNone(s.picker)

    def test_session_picker_replaces_old_view_and_clears_input_history(self):
        s = self.session()
        a = s.agent
        older = a.store.new(self.root, "previous")
        a.store.append(older, Message("user", "older text"))
        s.editor.insert("previous draft")
        s.editor.take(True)
        s.append(1, "newer text\n")
        s.pending.append("/resume")
        s.drain()
        for key in "previous":
            s.handle(key)
        s.handle("ENTER")
        self.finish(s)
        self.assertEqual(a.sid, older)
        visible = " ".join(v for _, v in s.lines)
        self.assertIn("older text", visible)
        self.assertNotIn("newer text", visible)
        self.assertFalse(s.editor.history)

    def test_session_start_failure_survives_transcript_reset(self):
        s = self.session()
        a = s.agent
        older = a.store.new(self.root, "older")
        s.append(1, "previous text\n")
        with patch.object(a, "start", side_effect=KisoError("SessionStart blocked")):
            s.start("/resume older")
            self.finish(s)
        self.assertEqual(a.sid, older)
        visible = " ".join(v for _, v in s.lines)
        self.assertIn("SessionStart blocked", visible)
        self.assertNotIn("previous text", visible)

    def test_readonly_search_tasks_and_transcript(self):
        s = self.session()
        a = s.agent
        s.session.execute("/task 見直し")
        s.session.execute("/loop 15m 追加")
        s.handle("\x14")
        self.assertEqual(len(s.picker.matches), 2)
        s.handle("追")
        s.handle("ENTER")
        self.assertIn("追加", s.detail)
        s.handle("ESC")
        s.handle("ESC")
        a.store.append(
            a.sid,
            Message(
                "user", "hello", media=[Media("image/png", "raw-data")], native={"sig": "signed"}
            ),
        )
        a.store.append(
            a.sid, Message("assistant", calls=[Call("Open", {"secret": "hidden-value"})])
        )
        s.handle("\x0f")
        self.assertIn("Open", s.picker.current.key)
        self.assertNotIn("hidden-value", s.picker.current.key)
        s.handle("g")
        self.assertEqual(len(s.picker.matches), 1)
        s.handle("ENTER")
        self.assertIn("image/png", s.detail)
        self.assertNotIn("raw-data", s.detail)
        self.assertNotIn("signed", str(a.store.recent(a.sid)))
        s.handle("q")
        s.handle("\x0f")
        self.assertIsNone(s.picker)
        s.handle("?")
        self.assertIn("Alt+P", s.detail)
        s.handle("?")
        self.assertIsNone(s.detail)

    def test_draw_and_paste(self):
        s = self.session()

        class Window:
            def __init__(self):
                self.rows = []
                self.size = (25, 80)

            def addstr(self, y, x, v, style):
                self.rows.append((y, x, v))

            def erase(self):
                self.rows.clear()

            def getmaxyx(self):
                return self.size

            def move(self, y, x):
                self.cursor = y, x

            def refresh(self):
                pass

        s.window = w = Window()
        s.colors = [0] * 6
        s.curses = SimpleNamespace(error=OSError, A_DIM=0, A_BOLD=0)
        s.bindings = {}
        s.append(0, "+plus\n-minus\n")
        s.editor.insert("123あ")
        s.draw()
        self.assertTrue(w.rows)
        self.assertEqual(w.cursor, (23, 9))
        w.get_wch = iter("\x1bp").__next__
        s.read_key()
        s.draw()
        self.assertTrue(any("モデルの切り替え" in r[2] for r in w.rows))
        w.get_wch = iter("\x1b[200~demo\r\n\x1b[201~").__next__
        s.read_key()
        self.assertEqual(s.picker.query, "demo")
        s.handle("ESC")
        s.handle("\x0f")
        s.draw()
        s.handle("ESC")
        self.assertEqual(s.editor.text, "123あ")
        w.get_wch = iter("\x1b[200~abc\r\n次\x1b[201~").__next__
        s.read_key()
        self.assertEqual(s.editor.text, "123あabc\n次")
        s.questions.append(Question("approve", ""))
        w.get_wch = iter("\x1b[200~y\n\x1b[201~").__next__
        s.read_key()
        self.assertFalse(s.questions[0].editor.text)
        s.draw()
        self.assertTrue(any("[y/N]" in row[2] for row in w.rows))
        w.size = (6, 30)
        s.draw()
        self.assertTrue(any("too small" in row[2] for row in w.rows))

    @unittest.skipUnless(os.name == "posix", "POSIX terminal required")
    def test_real_terminal(self):
        try:
            import curses  # noqa: F401 - verify the platform provides this optional module
            import pty
            import termios
        except ImportError:
            self.skipTest("No curses or PTY support")
        try:
            master, slave = pty.openpty()
        except OSError:
            self.skipTest("No PTY available")
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        termios.tcsetwinsize(slave, (32, 102))
        script = self.home / "test.jsonl"
        script.write_text(
            "\n".join(
                map(
                    json.dumps,
                    [
                        {
                            "calls": [
                                {
                                    "name": "Write",
                                    "arguments": {"file_path": "deny", "content": "denied"},
                                }
                            ]
                        },
                        "ANSWER_ONE",
                        {
                            "calls": [
                                {
                                    "name": "Write",
                                    "arguments": {"file_path": "allow", "content": "こんにちは"},
                                }
                            ]
                        },
                        "ANSWER_TWO",
                    ],
                )
            )
        )
        proc = subprocess.Popen(
            [
                sys.executable,
                "-S",
                "-m",
                "kiso",
                "--bare",
                "--tui",
                "fullscreen",
                "--cwd",
                str(self.root),
                "--home",
                str(self.home),
                "--script",
                str(script),
            ],
            cwd=Path(__file__).resolve().parents[1],
            env={**os.environ, "TERM": "xterm-256color", "LC_ALL": "C.UTF-8"},
            stdout=slave,
            stdin=slave,
            stderr=slave,
        )
        captured = bytearray()

        def until(value):
            target = value.encode()
            deadline = time.monotonic() + 6
            offset = len(captured)
            while time.monotonic() < deadline:
                if not select.select([master], [], [], 0.1)[0]:
                    if proc.poll() is not None:
                        break
                    continue
                captured.extend(os.read(master, 8192))
                if target in captured[offset:]:
                    return
            self.fail(f"did not see {value!r} in " + captured[-1600:].decode(errors="replace"))

        try:
            until("KISO")
            os.write(master, b"\x1bk")
            until("コマンドとスキル")
            os.write(master, b"\x03")
            until("待機中")
            os.write(master, b"\x1bp")
            until("モデルの切り替え")
            os.write(master, b"\x03")
            until("待機中")
            os.write(master, "テスト\r".encode())
            until("y/N")
            os.write(master, b"\r")
            until("ANSWER_ONE")
            os.write(master, b"second\r")
            until("y/N")
            os.write(master, b"y\r")
            until("ANSWER_TWO")
            os.write(master, b"/tui classic\r")
            until("2004l")
            os.write(master, b"/exit\r")
            self.assertEqual(proc.wait(timeout=5), 0)
            self.assertFalse((self.root / "deny").exists())
            self.assertEqual((self.root / "allow").read_text(), "こんにちは")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
