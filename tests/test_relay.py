import contextlib
import io
import json
import shutil
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from kiso.cli import main, parser
from kiso.config import Config
from kiso.relay import VERSION, pick, pull, receive, request, run
from kiso.storage import Store
from kiso.types import Call, Message
from kiso.util import KisoError, dumps, uid

from .test_core import Fixture


class RelayTests(Fixture):
    def setUp(self):
        super().setUp()
        self.other = self.root.parent / "elsewhere"
        self.other.mkdir()
        self.remotehome = self.root.parent / "state-remote"
        (self.other / "remote-file.txt").write_text("Hello")
        code = "import sys;sys.path.insert(0,sys.argv.pop(1));from kiso.cli import main;raise SystemExit(main())"
        self.argv = [
            sys.executable,
            "-I",
            "-S",
            "-c",
            code,
            str(Path(__file__).resolve().parents[1]),
            "relay",
            "--home",
            str(self.remotehome),
            "--cwd",
            str(self.other),
            "--bare",
            "--demo",
        ]
        self.cfg = {"environments": {"lab": {"command": self.argv, "timeout": 8}}}
        self.config.data = self.cfg

    def cli(self, *args, text="", rc=0):
        out = io.StringIO()
        with (
            patch("sys.stdin", io.StringIO(text)),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            value = main(
                [
                    "--settings",
                    dumps(self.cfg),
                    "--cwd",
                    str(self.root),
                    "--home",
                    str(self.home),
                    *args,
                ]
            )
        self.assertEqual(value, rc, out.getvalue())
        return out.getvalue()

    def test_cli_and_portable_history(self):
        lines = self.cli(
            "--environment",
            "lab",
            "--correlation-id",
            "session-A",
            "-p",
            "First",
            "--output-format",
            "stream-json",
            "--include-partial-messages",
        )
        events = [json.loads(x) for x in lines.splitlines()]
        self.assertEqual(events[-1]["type"], "result")
        self.assertIn("remote-file.txt", events[-1]["result"])
        self.assertIn("stream_event", [x["type"] for x in events])
        self.assertEqual(events[-1]["correlation_id"], "session-A")
        sid = events[-1]["session_id"]
        out = json.loads(
            self.cli("--cloud", "--resume", sid, "--output-format", "json", text="Another")
        )
        self.assertEqual(out["session_id"], sid)
        listing = json.loads(self.cli("--teleport", "--environment", "lab"))
        self.assertEqual(listing[0]["session_id"], sid)
        result = json.loads(self.cli("--teleport", sid, "--environment", "lab", "-p"))
        local = result["session_id"]
        self.assertNotEqual(local, sid)
        messages = self.db.history(local)
        self.assertEqual([x.text for x in messages if x.role == "user"], ["First", "Another"])
        self.assertTrue(all(not msg.native for msg in messages))
        self.assertFalse((self.root / "remote-file.txt").exists())
        self.assertIn("offline", self.cli("--demo", "--resume", local, "-p", "continue"))
        self.assertEqual(self.db.info(local)["meta"]["remote_source"], "lab")

    def test_session_scope(self):
        with contextlib.closing(Store(self.remotehome)) as db:
            sid = db.new(self.other, "private")
        self.assertFalse(request(self.config, None, "sessions"))
        with self.assertRaisesRegex(KisoError, "Only relay sessions"):
            pull(self.config, self.db, "lab", sid)
        for args in (
            ("--environment", "missing"),
            ("--cloud", "--model", "demo:test"),
            ("--cloud", "--tools", "Bash"),
            ("--cloud", "--ask-tools", "Read"),
            ("--cloud", "--require-tools", "Read"),
            ("--cloud", "--context-window", "4096"),
            ("--cloud", "--system-prompt", "ignored"),
            ("--cloud", "--add-dir", "other"),
            ("--local-models-only", "--cloud", "-p", "no remote inference"),
            ("--cloud", "--sandbox"),
            ("--environment", "lab", "--ref", "main", "prompt"),
            ("--correlation-id", "bad"),
            ("--remote", "--ref", "main", "run"),
            ("--environment", "lab", "--restricted"),
        ):
            self.cli(*args, rc=2)
        self.config.data["environments"]["lab"]["command"] = "not an array"
        with self.assertRaises(KisoError):
            request(self.config, "lab", "sessions")

    def test_untrusted_runner_and_mismatched_frame(self):
        (self.root / ".kiso").mkdir()
        (self.root / ".kiso/settings.json").write_text(dumps(self.cfg))
        cfg = Config.load(self.root, home=self.home, trust=True)
        with self.assertRaises(KisoError):
            pick(cfg)
        for text in ("not-json", '{"protocol":"other"}', "{}"):
            self.cfg["environments"]["lab"]["command"] = [
                sys.executable,
                "-I",
                "-S",
                "-c",
                f"print({text!r})",
            ]
            with self.assertRaises(KisoError):
                request(self.config, "lab", "sessions")

    @unittest.skipUnless(shutil.which("git"), "Git missing")
    def test_remote_ref_worktree_and_diff(self):
        def git(*args):
            subprocess.run(
                [
                    "git",
                    "-c",
                    "user.email=test@example.invalid",
                    "-c",
                    "user.name=Unit",
                    "-c",
                    "core.hooksPath=/dev/null",
                    *args,
                ],
                cwd=self.other,
                check=True,
                capture_output=True,
            )

        git("init", "-b", "main")
        git("add", "remote-file.txt")
        git("commit", "-m", "baseline")
        self.argv.append("--worktree")
        data = request(self.config, "lab", "query", prompt="hello", ref="main")
        self.assertFalse(data["is_error"])
        tree = Path(data["worktree"])
        self.assertTrue((tree / ".git").is_file())
        self.assertNotEqual(self.other, tree)
        (tree / "remote-file.txt").write_text("modified in isolation")
        delta = self.cli("remote-diff", data["session_id"], "--environment", "lab")
        self.assertIn("+modified in isolation", delta)
        self.assertEqual((self.other / "remote-file.txt").read_text(), "Hello")
        for bad in ("--opt", "../../other", "main:readme", "file\nline"):
            with self.assertRaises(KisoError):
                request(self.config, None, "query", prompt="hello", ref=bad)

    def test_transfer_excludes_native_and_repairs_interrupted_calls(self):
        remote_id = uid()
        messages = [
            Message("user", "start", native={"secret": "keep private"}),
            Message("assistant", calls=[Call("Write", {"file_path": "untouched"}, "call123")]),
        ]
        data = {"messages": [m.encode() for m in messages], "session_id": remote_id}
        with patch("kiso.relay.request", return_value=data):
            local = pull(self.config, self.db, "lab", remote_id)
        history = self.db.history(local)
        self.assertNotEqual(local, remote_id)
        self.assertFalse(history[0].native)
        self.assertEqual([m.role for m in history], ["user", "assistant", "tool"])
        self.assertEqual(history[-1].call_id, "call123")
        self.assertTrue(history[-1].error)
        self.assertFalse((self.root / "untouched").exists())

    def test_transfer_rejects_partial_and_malformed_sessions_atomically(self):
        original = self.db.sessions(self.root)
        remote_id = uid()
        start = {"role": "user", "text": "valid"}
        for record in (
            None,
            {},
            {"role": "system", "text": "ignored"},
            {"role": "user", "text": {}},
            {"role": "tool", "call_id": []},
            {"role": "assistant", "calls": {}},
            {"role": "assistant", "calls": [{}]},
            {"role": "assistant", "calls": [{"name": "Read", "arguments": {}, "id": []}]},
            {"role": "assistant", "calls": [{"name": "Read", "arguments": {"x": float("inf")}}]},
            {"role": "user", "media": [{"mime": "image/png", "data": "%%%"}]},
            {"role": "user", "text": "\ud800"},
        ):
            data = {"messages": [start, record], "session_id": remote_id}
            with self.subTest(record=record), patch("kiso.relay.request", return_value=data):
                with self.assertRaises(KisoError):
                    pull(self.config, self.db, "lab", remote_id)
                self.assertEqual(original, self.db.sessions(self.root))
        for data in ({}, {"messages": []}, {"messages": [start], "session_id": uid()}):
            with patch("kiso.relay.request", return_value=data), self.assertRaises(KisoError):
                pull(self.config, self.db, "lab", remote_id)
        self.assertEqual(original, self.db.sessions(self.root))
        with self.db.write() as conn:
            conn.execute(
                "CREATE TEMP TRIGGER refuse_insert BEFORE INSERT ON messages "
                "WHEN NEW.kind='assistant' BEGIN SELECT RAISE(ABORT, 'test fault'); END"
            )
        data = {"messages": [start, {"role": "assistant", "text": "ok"}], "session_id": remote_id}
        with (
            patch("kiso.relay.request", return_value=data),
            self.assertRaises(sqlite3.IntegrityError),
        ):
            pull(self.config, self.db, "lab", remote_id)
        self.assertEqual(original, self.db.sessions(self.root))
        self.assertFalse(self.db.rows("SELECT * FROM messages"))

    def test_invalid_and_fragmented_frames(self):
        def frame(**kwargs):
            return dumps({"protocol": VERSION, "correlation": "unit", **kwargs}) + "\n"

        def run_with(text):
            def process(*args, on_data, **kwargs):
                for start in range(0, len(text), 13):
                    on_data(text[start : start + 13])
                return 0, ""

            with patch("kiso.relay.run_process", process):
                return request(self.config, None, "query", stream=events.append, correlation="unit")

        events = []
        self.assertEqual(run_with(frame(event={"info": "次"}) + frame(data="結果")), "結果")
        self.assertEqual(events, [{"info": "次"}])
        for text in (
            frame(event=[]),
            frame(data={}, event={}),
            frame(data={}) + frame(data={}),
            frame(data={}).rstrip(),
            frame(error="failed"),
            frame(correlation="unknown", data={}),
        ):
            with self.assertRaises(KisoError):
                run_with(text)
        with patch("kiso.relay.MAX_OUTPUT", 120), self.assertRaisesRegex(KisoError, "16 MB"):
            run_with(frame(data="例" * 40))
        with self.assertRaisesRegex(KisoError, "1 MB"):
            request(self.config, None, "query", prompt="例" * 400000)

    def test_receive_accepts_only_relay_sessions_and_worker_limits(self):
        args = parser().parse_args(["--demo", "--max-turns", "1"])
        frames = []

        def dispatch(op, **kwargs):
            return receive(
                self.config,
                args,
                {"op": op, "stream": True, "correlation": "unit", **kwargs},
                lambda **frame: frames.append(frame),
            )

        for op, values in (
            ("unknown", {}),
            ("transcript", {}),
            ("diff", {"session": self.sid}),
            ("query", {"prompt": None}),
            ("query", {"prompt": "resume", "session": self.sid}),
            ("query", {"prompt": "test", "budget": -1}),
            ("query", {"prompt": "test", "ref": "main"}),
        ):
            with self.assertRaises(KisoError):
                dispatch(op, **values)
        result = dispatch("query", prompt="show @private", max_turns=100, budget=1)
        self.assertTrue(result["is_error"])
        self.assertEqual(result["num_turns"], 1)
        sid = result["session_id"]
        self.assertEqual([s["session_id"] for s in dispatch("sessions")], [sid])
        history = dispatch("transcript", session=sid)["messages"]
        self.assertFalse(any(m["native"] for m in history))
        self.assertTrue(frames)
        with self.assertRaisesRegex(KisoError, "new sessions"):
            dispatch("query", prompt="again", session=sid, ref="main")

    def test_stdio_runner_rejects_malformed_input(self):
        ns = parser().parse_args(["--demo"])
        for line in (b"", b"{}", b"[]\n", b"{}\n", b"{" * 100 + b"\n"):
            output = io.StringIO()
            with patch("sys.stdin") as stream, contextlib.redirect_stdout(output):
                stream.buffer = io.BytesIO(line)
                self.assertEqual(run(self.config, ns), 1)
                self.assertIn("error", json.loads(output.getvalue()))
