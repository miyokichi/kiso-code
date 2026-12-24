import contextlib
import io
import json
import os
import queue
import shutil
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from kiso.agent import Agent, Options
from kiso.cli import main, parser
from kiso.commands import Terminal
from kiso.config import Config
from kiso.io import Printer, StreamHost
from kiso.providers import Script
from kiso.types import Call, Reply
from kiso.util import KisoError, dumps
from tests.test_core import Fixture


class CLI(Fixture):
    def run_cli(self, *args, stdin="", rc=0):
        out, err = io.StringIO(), io.StringIO()
        env = {
            "KISO_HOME": str(self.home),
            "PATH": os.environ.get("PATH", ""),
            "HOME": str(self.home.parent),
        }
        with (
            patch("sys.stdin", io.StringIO(stdin)),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
            patch.dict(os.environ, env, clear=True),
        ):
            code = main([*args, "--cwd", str(self.root)])
        self.assertEqual(code, rc, (args, out.getvalue(), err.getvalue()))
        return out.getvalue(), err.getvalue()

    def test_offline_map_and_search(self):
        from kiso.types import Message

        (self.root / "example.py").write_text("class Offline:\n    pass")
        self.db.append(self.sid, Message("user", "以前の相談はこちら"))
        self.db.append(self.sid, Message("assistant", "相談の続き"))
        with patch("kiso.providers.http.urlopen", side_effect=AssertionError("network")):
            text, _ = self.run_cli("map", "offline")
            self.assertIn("@example.py#L1-L2", text)
            text, _ = self.run_cli("map", "--output-format", "json", "offline")
            self.assertEqual(json.loads(text)["items"][0]["name"], "Offline")
            text, _ = self.run_cli("search", "以前")
            self.assertIn("kiso --resume " + self.sid, text)
            text, _ = self.run_cli(
                "search", "相談", "--resume", self.sid, "--output-format", "json"
            )
            self.assertEqual(len(json.loads(text)["matches"]), 2)
            self.run_cli("search", "以前", "--no-session-persistence", rc=2)
            self.assertEqual(len(self.db.sessions(self.root)), 1)

    def test_literal_file_mentions(self):
        name = self.root / "a.txt"
        name.write_text("not part of the prompt")
        self.run_cli(
            "--no-file-mentions",
            "--demo",
            "--bare",
            "--tools",
            "Read",
            "--name",
            "literal",
            "-p",
            "@a.txt @a.txt#L99",
        )
        sid = self.db.resolve(self.root, "literal")
        self.assertEqual(self.db.history(sid)[0].text, "@a.txt @a.txt#L99")
        self.run_cli("--demo", "--bare", "--tools", "Read", "--name", "included", "-p", "@a.txt#L1")
        history = self.db.history(self.db.resolve(self.root, "included"))
        self.assertIn("not part of the prompt", history[0].text)
        self.assertNotIn("not part of the prompt", history[-1].text)
        self.assertFalse(
            json.loads(self.run_cli("search", "not part", "--output-format", "json")[0])["matches"]
        )

    def test_verified_file_restore_with_spaces(self):
        name = "sample file.txt"
        self.files.edit("Write", {"file_path": name, "content": "new"})
        args = ("undo-file", self.sid, name)
        report = json.loads(self.run_cli(*args, "--output-format", "json")[0])
        self.assertTrue(report["delete"])
        self.assertTrue((self.root / name).exists())
        self.run_cli(*args, "apply", "stale", rc=2)
        self.assertTrue((self.root / name).exists())
        preview, _ = self.run_cli(*args)
        self.assertIn("削除", preview)
        self.run_cli(*args, "apply", report["revision"])
        self.assertFalse((self.root / name).exists())

    def test_single_file_restore_respects_saved_worktree(self):
        work = self.root / ".kiso" / "worktrees" / "isolate"
        work.mkdir(parents=True)
        (work / ".git").write_text("gitdir: test")
        for path in (self.root / "a.txt", work / "a.txt"):
            self.db.replace(self.files.checkpoint, path, None, b"current", None)
        self.db.update(self.sid, worktree=str(work))
        diff = json.loads(self.run_cli("diff", "--resume", self.sid, "--output-format", "json")[0])
        self.assertEqual([f["path"] for f in diff["files"]], ["a.txt"])
        self.run_cli("undo-file", self.sid, "a.txt", "apply")
        self.assertFalse((work / "a.txt").exists())
        (work / ".git").unlink()
        self.run_cli("undo-file", self.sid, "a.txt", "apply", rc=2)
        self.assertEqual((self.root / "a.txt").read_text(), "current")

    def test_numeric_only_switch(self):
        with patch("kiso.providers.http.urlopen", side_effect=AssertionError("network")):
            _, error = self.run_cli(
                "--bare", "--local-models-only", "--model", "openai:test", "-p", "hello", rc=2
            )
            self.assertIn("Local models only", error)
            _, error = self.run_cli(
                "--local-models-only", "models", "list", "--backend", "gemini", rc=2
            )
            self.assertIn("Local models only", error)
            out, _ = self.run_cli("--local-models-only", "--demo", "--tools", "", "-p", "works")
            self.assertIn("works", out)
            out, _ = self.run_cli("--local-models-only", "doctor")
            self.assertTrue(json.loads(out)["local_models_only"])
            out, _ = self.run_cli("--bare", "--local-models-only", "--demo", "-p", "/status")
            self.assertTrue(json.loads(out)["local_models_only"])

    def test_offline_help_matches_the_runtime(self):
        from kiso.catalog import BUILTINS
        from kiso.cli import COMMANDS
        from kiso.commands import COMMANDS as SLASH
        from kiso.hooks import EVENTS

        with patch.object(Config, "load", side_effect=AssertionError("configuration accessed")):
            raw, _ = self.run_cli("help", "--output-format=json")
            items = json.loads(raw)

            def inventory(*kinds):
                return {
                    key
                    for item in items
                    if item["kind"] in kinds
                    for key in [item["name"], *item["aliases"]]
                }

            self.assertEqual(inventory("cli"), COMMANDS)
            self.assertEqual(inventory("command", "skill"), {"/" + n for n in SLASH})
            self.assertEqual(inventory("tool"), set(BUILTINS))
            self.assertEqual(inventory("hook"), set(EVENTS))
            self.assertEqual(inventory("option"), set(parser()._option_string_actions))
            for item in items:
                self.assertTrue(item["description"])
                if item["kind"] == "tool":
                    self.assertEqual(item["input_schema"], BUILTINS[item["name"]].schema)
            raw, _ = self.run_cli("help", "Edit", "--output-format", "json")
            self.assertEqual(json.loads(raw)[0]["optional"], ["replace_all"])
            raw, _ = self.run_cli("help")
            self.assertIn("kiso help", raw)
            raw, _ = self.run_cli(
                "--safe-mode",
                "--bare",
                "--settings",
                "does-not-exist.json",
                "--output-format=json",
                "help",
                "--bare",
            )
            self.assertEqual(json.loads(raw)[0]["name"], "--bare")

    def test_help_lookup(self):
        for query, expected in (
            ("モデル", "/model"),
            ("agents", "バックグラウンド"),
            ("/agents", "子エージェント"),
            ("/quit", "/exit"),
            ("--provider", "--backend"),
            ("--no-chrome", "--chrome"),
            ("--cwd", "ディレクトリ"),
            ("--output-format", "出力"),
            ("--plan-model", "計画モード"),
            ("PreToolUse", "フック"),
            ("Edit", "old_string"),
            ("skills", "/slides"),
        ):
            with self.subTest(query=query):
                text, _ = self.run_cli("help", query)
                self.assertIn(expected, text)
        text, _ = self.run_cli("help", "kiso", "tools")
        self.assertIn("MCP", text)
        _, err = self.run_cli("help", "xyz-no-such-flag", rc=2)
        self.assertIn("kiso help all", err)
        raw, _ = self.run_cli("-p", "--bare", "--demo", "/help /model", "--output-format", "json")
        self.assertIn("--id", json.loads(raw)["result"])

    def test_require_tools(self):
        raw, _ = self.run_cli(
            "-p", "--demo", "now", "--require-tools", "Glob", "--output-format", "json"
        )
        self.assertEqual(json.loads(raw)["tool_successes"], {"Glob": 1})
        raw, _ = self.run_cli(
            "-p", "--demo", "now", "--require-tools", "Glob,Read", "--output-format", "json", rc=1
        )
        event = json.loads(raw)
        self.assertTrue(event["is_error"])
        self.assertEqual(event["subtype"], "error_required_tools")

    def test_diff_session_without_git_or_model(self):
        self.db.update(self.sid, name="my-change")
        self.files.edit("Write", {"file_path": "edit", "content": "code\n"})
        raw, _ = self.run_cli("diff", "--resume", "my-change")
        self.assertIn("+code", raw)
        raw, _ = self.run_cli(
            "diff", "--resume", self.sid, str(self.files.checkpoint), "--output-format", "json"
        )
        summary = json.loads(raw)
        self.assertEqual(summary["checkpoint"], self.files.checkpoint)
        self.assertEqual(summary["files"][0]["added"], 1)
        raw, _ = self.run_cli(
            "diff",
            "--resume",
            "my-change",
            "--disallowed-tools",
            "Read(./edit)",
            "--output-format",
            "json",
        )
        self.assertFalse(json.loads(raw)["files"])
        raw, _ = self.run_cli("--demo", "-p", "--resume", "my-change", "/diff session")
        self.assertIn("+code", raw)

    def test_print(self):
        (self.root / "abc").write_text("test")
        raw, _ = self.run_cli("-p", "--demo", "now", "--output-format", "json")
        event = json.loads(raw)
        self.assertIn("abc", event["result"])
        self.assertEqual(event["type"], "result")
        self.assertEqual(event["num_turns"], 2)
        reply, _ = self.run_cli(
            "-c",
            "-p",
            "--demo",
            "--tools",
            "",
            "-m",
            "fake",
            "--output-format",
            "json",
            stdin="from stdin",
        )
        self.assertIn("from stdin", json.loads(reply)["result"])
        self.assertEqual(json.loads(reply)["session_id"], event["session_id"])
        out, _ = self.run_cli(
            "-p",
            "--resume",
            event["session_id"],
            "--fork-session",
            "--name",
            "copy",
            "--demo",
            "--output-format",
            "json",
            "hello",
        )
        new = json.loads(out)["session_id"]
        self.assertNotEqual(event["session_id"], new)
        self.assertEqual(self.db.resolve(self.root, "copy"), new)
        out, _ = self.run_cli("sessions", "--output-format", "json")
        self.assertTrue(any(r["id"] == new for r in json.loads(out)))

    def test_ndjson(self):
        users = [
            {"type": "user", "message": {"role": "user", "content": "first"}},
            {
                "type": "user",
                "message": {"role": "user", "content": [{"type": "text", "text": "second"}]},
            },
        ]
        params = [
            "-p",
            "--demo",
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--include-partial-messages",
            "--replay-user-messages",
            "--tools",
            "",
        ]
        out, err = self.run_cli(*params, stdin="\n".join(map(dumps, users)))
        self.assertFalse(err)
        objs = [json.loads(line) for line in out.splitlines()]
        self.assertEqual(objs[0]["subtype"], "init")
        self.assertEqual([o["type"] for o in objs].count("user"), 2)
        self.assertEqual([o["type"] for o in objs].count("result"), 2)
        deltas = [o["event"]["type"] for o in objs if o["type"] == "stream_event"]
        self.assertEqual(deltas.count("content_block_delta"), 2)
        self.assertEqual(deltas.count("message_start"), 2)
        self.assertEqual(deltas.count("message_stop"), 2)
        self.assertTrue(objs[-1]["result"].endswith("second"))
        ctrl = {"type": "control_request", "request_id": "1", "request": {"subtype": "initialize"}}
        raw, _ = self.run_cli(*params, stdin=dumps(ctrl))
        self.assertIn('"control_response"', raw)
        raw, _ = self.run_cli(*params, stdin='{"nope":1}', rc=2)
        self.assertTrue(json.loads(raw)["is_error"])

    def test_sdk_launch_settings_before_first_message(self):
        params = [
            "-p",
            "--bare",
            "--demo",
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--await-initialize",
            "--initialize-fields=settings",
        ]
        request = {
            "type": "control_request",
            "request_id": "1",
            "request": {"subtype": "initialize", "settings": {"permissions": {"deny": ["Glob"]}}},
        }
        user = {"type": "user", "content": "list"}
        out, _ = self.run_cli(*params, stdin=dumps(request) + "\n" + dumps(user))
        events = [json.loads(x) for x in out.splitlines()]
        init = next(e for e in events if e.get("subtype") == "init")
        self.assertNotIn("Glob", init["tools"])
        reply = next(e for e in events if e["type"] == "control_response")
        self.assertTrue(reply["response"]["response"]["settings_applied"])
        self.assertEqual(events[-1]["type"], "result")
        for data in ("", dumps(user), dumps({**request, "request": {"subtype": "initialize"}})):
            out, _ = self.run_cli(*params, stdin=data, rc=2)
            self.assertTrue(json.loads(out)["is_error"])
        self.run_cli(*params, "--settings", "{}", stdin=dumps(request), rc=2)
        self.run_cli(*params[:-2], params[-1], stdin=dumps(request), rc=2)

    def test_failed_initialize_rejects_queued_work(self):
        params = ["-p", "--demo", "--input-format", "stream-json", "--output-format", "stream-json"]
        for config in (
            {"settings": {"permissions": {"deny": ["Read"]}}},
            {"systemPrompt": 7},
            {"plugins": [{"path": "."}]},
            {"sdkMcpServers": ["other"]},
        ):
            init = {
                "type": "control_request",
                "request_id": "1",
                "request": {"subtype": "initialize", **config},
            }
            out, _ = self.run_cli(
                *params,
                "--restricted",
                stdin=dumps(init) + "\n" + dumps({"type": "user", "content": "list"}),
                rc=2,
            )
            self.assertEqual(json.loads(out)["response"]["subtype"], "error")

    def test_init_errors(self):
        for flags in (
            ["--fork-session"],
            ["--max-turns", "0"],
            ["--input-format", "stream-json"],
            ["--backend", "missing"],
            ["--resume", "none"],
            ["--permission-prompts", "stdio"],
            ["--no-session-persistence", "-c"],
            ["--system-prompt", "a", "--system-prompt-file", "x"],
        ):
            raw, err = self.run_cli("-p", *flags, rc=2)
            self.assertIn("kiso:", err)
        raw, err = self.run_cli(
            "-p", "--demo", "--max-turns", "1", "--output-format", "json", "a", rc=1
        )
        self.assertEqual(json.loads(raw)["subtype"], "error_max_turns")
        self.assertFalse(err)

    def test_cli_edit(self):
        file = Path(__file__).resolve().parents[1] / "examples/edit.jsonl"
        raw, _ = self.run_cli(
            "-p",
            "edit",
            "--script",
            str(file),
            "--permission-mode",
            "acceptEdits",
            "--verbose",
            "--name",
            "cli-test",
            "--output-format",
            "json",
        )
        sid = json.loads(raw)["session_id"]
        self.assertIn("こんにちは", (self.root / "hello.py").read_text())
        out, _ = self.run_cli("history", "cli-test")
        self.assertIn("hello.py", out)
        out, _ = self.run_cli("export", sid, str(self.root / "t.jsonl"))
        self.assertEqual(len((self.root / "t.jsonl").read_text().splitlines()), 10)
        cp = json.loads(self.run_cli("rewind", sid)[0])[0]["idx"]
        self.assertTrue(json.loads(self.run_cli("rewind", sid, str(cp))[0])["dry_run"])
        self.run_cli("rewind", sid, str(cp), "both", "apply")
        self.assertFalse((self.root / "hello.py").exists())

    def test_management(self):
        for cmd in (
            "doctor",
            "tools",
            "skills",
            "models",
            "config",
            "agents",
            "sessions",
            "plugin",
            "mcp",
        ):
            raw, _ = self.run_cli(cmd)
            self.assertTrue(raw.strip())
        self.run_cli("trust")
        self.assertTrue(Config.load(self.root, home=self.home).trusted)
        self.run_cli("untrust")
        self.assertFalse(Config.load(self.root, home=self.home).trusted)
        resp, _ = self.run_cli("auth", "status", "--backend", "openai", rc=1)
        self.assertFalse(json.loads(resp)["configured"])
        self.run_cli("mcp", "add", "--transport", "http", "docs", "https://example.org/mcp")
        self.assertIn("docs", self.run_cli("mcp", "list")[0])
        self.run_cli("mcp", "remove", "docs")
        path = self.root / "myplugin/.claude-plugin"
        path.mkdir(parents=True)
        (path / "plugin.json").write_text('{"name":"myplugin"}')
        self.run_cli("plugin", "validate", str(path.parent))
        self.run_cli("plugin", "install", str(path.parent))
        self.assertIn("myplugin", self.run_cli("plugin", "list")[0])
        self.run_cli("plugin", "uninstall", "myplugin")
        self.assertTrue(path.is_dir())

    def test_print_commands(self):
        for command in ("/help", "/context", "/tools", "/model", "/status", "/sessions", "/usage"):
            out, _ = self.run_cli("-p", "--demo", command, "--output-format", "json")
            self.assertFalse(json.loads(out)["is_error"], command)
        out, _ = self.run_cli("-p", "--demo", "/plan find", "--output-format", "json")
        self.assertEqual(json.loads(out)["type"], "result")
        self.run_cli("-p", "--demo", "/mode plan", rc=2)

    def test_debug_log(self):
        path = self.root / "meta.jsonl"
        self.run_cli("-p", "--demo", "--debug-file", str(path), "private info")
        self.assertNotIn("private info", path.read_text())
        self.assertEqual(json.loads(path.read_text().splitlines()[0])["type"], "system")

    def test_local_labels(self):
        args = ["-p", "--demo", "--output-format", "json"]
        event = json.loads(
            self.run_cli(
                *args,
                "first",
                "--link-pr",
                "https://example.org/owner/repo/pull/31",
                "--metadata",
                "project=sample",
                "--metadata",
                "stage=dev",
            )[0]
        )
        self.run_cli(*args, "another session", "--link-pr", "32")
        second = json.loads(self.run_cli(*args, "continue", "--from-pr", "31")[0])
        self.assertEqual(event["session_id"], second["session_id"])
        rows = json.loads(self.run_cli("sessions", "--from-pr", "31", "--output-format", "json")[0])
        self.assertEqual(rows[0]["tags"], {"project": "sample", "stage": "dev"})
        self.assertEqual(len(rows), 1)
        self.run_cli(*args, "fail", "--from-pr", "99", rc=2)
        self.run_cli(*args, "fail", "--metadata", "authToken=secret", rc=2)

    def test_diagnostics(self):
        with Agent(self.config, store=self.db, provider=Script(["done", "ok"])) as a:
            t = Terminal(a, Printer(stream=io.StringIO()), parser().parse_args([]))
            t.execute("/team-onboarding")
            report = t.execute("/skill-doctor")
            doc = next(x for x in report if x["skill"] == "team-onboarding")
            self.assertEqual(doc["invocations"], 1)
            self.assertGreater(doc["body_tokens"], 30)
            self.assertEqual(t.execute("/tags test=yes"), {"test": "yes"})
            self.assertEqual(t.execute("/tags clear"), {})
            self.assertEqual(t.execute("/pr #12"), "12")
            self.assertEqual(t.execute("/pr"), "12")
            self.assertFalse(t.execute("/privacy-settings")["telemetry"])
            self.assertFalse(t.execute("/fewer-permission-prompts")["saved"])

    def test_suggestions(self):
        path = self.root / "responses.jsonl"
        path.write_text('"the result"\n"run the tests"\n')
        out, _ = self.run_cli(
            "-p",
            "--script",
            str(path),
            "--output-format",
            "stream-json",
            "--verbose",
            "--prompt-suggestions",
            "implement",
        )
        events = [json.loads(line) for line in out.splitlines()]
        self.assertEqual(events[-1]["type"], "prompt_suggestion")
        self.assertEqual(events[-1]["suggestion"], "run the tests")
        self.assertEqual(events[-2]["result"], "the result")
        self.assertEqual(events[-2]["modelUsage"]["script:script"]["requests"], 2)
        self.assertNotIn("run the tests", self.run_cli("history", events[-2]["session_id"])[0])
        self.run_cli("-p", "--demo", "--prompt-suggestions", "go", rc=2)

    def test_mcp_serve(self):
        (self.root / "foo.txt").write_text("hello")
        events = [
            {
                "jsonrpc": "2.0",
                "method": "initialize",
                "id": 1,
                "params": {"protocolVersion": "2025-11-25"},
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "method": "tools/list", "id": 2},
            {
                "jsonrpc": "2.0",
                "method": "tools/call",
                "id": 3,
                "params": {"name": "Read", "arguments": {"file_path": "foo.txt"}},
            },
            {
                "jsonrpc": "2.0",
                "method": "tools/call",
                "id": 4,
                "params": {"name": "Bash", "arguments": {"command": "whoami"}},
            },
            {"jsonrpc": "2.0", "id": 5, "method": "missing"},
        ]
        text, _ = self.run_cli("mcp", "serve", stdin="\n".join(map(dumps, events)))
        replies = [json.loads(line) for line in text.splitlines()]
        self.assertEqual(len(replies), 5)
        self.assertIn("hello", replies[2]["result"]["content"][0]["text"])
        self.assertTrue(replies[3]["result"]["isError"])
        self.assertEqual(replies[4]["error"]["code"], -32601)

    def test_background_lifecycle(self):
        self.run_cli("--demo", "--bg", "--no-session-persistence", "do not store", rc=2)
        self.assertFalse((self.home / "workers").exists())
        raw, _ = self.run_cli("--demo", "--bg", "--name", "bg-test", "go")
        info = json.loads(raw)
        until = time.monotonic() + 10
        while time.monotonic() < until:
            state = self.db.rows("SELECT state FROM workers WHERE sid=?", info["session_id"])[0][
                "state"
            ]
            if state == "completed":
                break
            time.sleep(0.08)
        self.assertEqual(state, "completed")
        output, _ = self.run_cli("logs", "bg-test")
        self.assertIn("offline demo", output)
        self.run_cli("rm", "bg-test")
        self.assertEqual(self.db.resolve(self.root, "bg-test"), info["session_id"])

    def _wait_worker(self, sid, *states):
        until = time.monotonic() + 8
        while time.monotonic() < until:
            state = self.db.rows("SELECT state FROM workers WHERE sid=?", sid)[0]["state"]
            if state in states:
                return state
            time.sleep(0.05)
        err = (self.home / "workers" / sid / "stderr.log").read_text()
        self.fail(f"Worker in {state!r}. {err}")

    def test_background_resume_and_fork(self):
        sid = json.loads(
            self.run_cli("-p", "--demo", "original", "--output-format", "json", "--tools", "")[0]
        )["session_id"]
        data = json.loads(self.run_cli("--bg", "--resume", sid, "--tools", "", "followup")[0])
        self.assertEqual(data["session_id"], sid)
        self._wait_worker(sid, "completed")
        self.assertIn("followup", self.db.history(sid)[-1].text)
        fork = json.loads(
            self.run_cli("--bg", "--resume", sid, "--fork-session", "--tools", "", "forked")[0]
        )["session_id"]
        self.assertNotEqual(fork, sid)
        self._wait_worker(fork, "completed")
        self.assertIn("original", self.db.history(fork)[0].text)
        self.assertNotIn("forked", self.db.history(sid)[-1].text)
        logs = self.run_cli("attach", fork)[0]
        self.assertIn("forked", logs)
        self.run_cli("respawn", fork)
        self._wait_worker(fork, "completed")
        self.assertEqual(self.run_cli("logs", fork)[0].count("forked"), 2)

    def test_detach(self):
        args = parser().parse_args(["--demo", "--tools", "", "--permission-mode", "plan"])
        with Agent(
            self.config,
            store=self.db,
            route=self.config.route(backend="demo"),
            options=Options(interactive=True),
        ) as a:
            a.start()
            a.query("before")
            a.change_mode("plan")
            t = Terminal(a, Printer(stream=io.StringIO()), args)
            data = t.execute("/background continue this")
            self.assertTrue(t.detached)
            sid = data["session_id"]
        self._wait_worker(sid, "completed")
        self.assertEqual(sid, a.sid)
        self.assertIn("continue this", self.db.history(sid)[-1].text)
        events = self.run_cli("logs", sid, "--output-format", "stream-json")[0]
        self.assertEqual(json.loads(events.splitlines()[0])["permissionMode"], "plan")

    def test_detach_keeps_active_directory_model_and_limits(self):
        from kiso.cli import make_options, make_policy, make_route

        sub = self.root / "資料"
        sub.mkdir()
        (sub / "inside.txt").touch()
        args = parser().parse_args(
            [
                "--demo",
                "--require-tools",
                "Glob",
                "--tools",
                "Glob,Read",
                "--context-window",
                "6144",
                "--autocompact",
                "off",
                "--no-file-mentions",
                "--system-prompt=--custom",
                "--append-system-prompt",
                "extra constraints",
                "--append-subagent-system-prompt",
                "for children",
                "--retries",
                "0",
                "--exclude-dynamic-system-prompt-sections",
            ]
        )
        with Agent(
            self.config,
            store=self.db,
            route=make_route(self.config, args),
            policy=make_policy(self.config, args),
            options=make_options(self.config, args, True),
        ) as a:
            a.start()
            a.switch_model("model:latest", literal=True)
            a.chdir(sub)
            t = Terminal(a, Printer(stream=io.StringIO()), args)
            sid = t.execute("/background check")["session_id"]
        self._wait_worker(sid, "completed")
        saved = json.loads((self.home / "workers" / sid / "request.json").read_text())
        flags = parser().parse_intermixed_args(saved["argv"])
        options = make_options(self.config, flags)
        self.assertEqual(options.required_tools, ["Glob"])
        self.assertEqual(options.system, "--custom")
        self.assertEqual(options.append_system, "extra constraints")
        self.assertEqual(options.append_child, "for children")
        self.assertEqual(options.auto_compact, 0)
        self.assertTrue(options.separate_context)
        self.assertTrue(options.disable_file_mentions)
        self.assertEqual(flags.context_window, 6144)
        self.assertEqual(flags.retries, 0)
        log = self.run_cli("logs", sid, "--output-format", "stream-json")[0]
        events = [json.loads(x) for x in log.splitlines()]
        init = next(e for e in events if e.get("subtype") == "init")
        self.assertEqual(init["cwd"], str(sub))
        self.assertEqual(init["model"], "demo:model:latest")
        self.assertIn("inside.txt", events[-1]["result"])

    def test_respawn_cannot_silently_switch_model(self):
        settings = self.home / "settings.json"

        def configure(model):
            settings.write_text(dumps({"profiles": {"lab": {"backend": "demo", "model": model}}}))

        configure("original")
        data = json.loads(self.run_cli("--bg", "--backend", "lab", "first")[0])
        sid = data["session_id"]
        self._wait_worker(sid, "completed")
        self.run_cli("respawn", sid, "--restricted", rc=2)
        self.run_cli("respawn", sid, "--model", "demo:other", rc=2)
        configure("different")
        self.run_cli("respawn", sid)
        self._wait_worker(sid, "failed")
        self.assertIn("model or endpoint changed", self.run_cli("logs", sid)[0])
        self.assertEqual(len([m for m in self.db.history(sid) if m.role == "user"]), 1)

    @unittest.skipUnless(shutil.which("git"), "Git unavailable")
    def test_exec_honors_and_restores_worktree(self):
        from kiso import git

        def execute(*args):
            return git.git(
                self.config,
                "-c",
                "user.name=Unit",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "commit.gpgsign=false",
                *args,
            )

        execute("init")
        (self.root / "sample").write_text("baseline")
        execute("add", "sample")
        execute("commit", "-m", "sample")
        data = json.loads(
            self.run_cli("--bg", "--worktree", "test", "--exec", "printf tree >> sample")[0]
        )
        sid = data["session_id"]
        self._wait_worker(sid, "completed")
        tree = Path(self.db.info(sid)["meta"]["worktree"])
        self.assertEqual((tree / "sample").read_text(), "baselinetree")
        self.run_cli("respawn", sid)
        self._wait_worker(sid, "completed")
        self.assertEqual((tree / "sample").read_text(), "baselinetreetree")
        self.run_cli("--bg", "--resume", sid, "--exec", "pwd")
        self._wait_worker(sid, "completed")
        self.assertIn(str(tree), self.run_cli("logs", sid)[0])
        self.assertEqual((self.root / "sample").read_text(), "baseline")
        tree.rename(tree.with_name("missing"))
        self.run_cli("--bg", "--resume", sid, "--exec", "pwd", rc=2)

    def test_detached_shell(self):
        self.run_cli("--bg", "--exec", "pwd", "--restricted", rc=2)
        self.run_cli("--bg", "--exec", "pwd", "--permission-mode", "plan", rc=2)
        self.run_cli("--bg", "--exec", "pwd", "--disallowed-tools", "Bash(pwd)", rc=2)
        sid = json.loads(self.run_cli("--bg", "--exec", "printf test")[0])["session_id"]
        self._wait_worker(sid, "completed")
        self.assertIn("test", self.run_cli("logs", sid)[0])
        sid = json.loads(self.run_cli("--bg", "--exec", "sleep 20")[0])["session_id"]
        self._wait_worker(sid, "running")
        self.run_cli("rm", sid, rc=2)
        self.run_cli("stop", sid)
        self._wait_worker(sid, "stopped")
        self.run_cli("kill", sid, rc=2)
        self.run_cli("rm", sid)

    def test_terminal(self):
        options = Options(interactive=True)
        printer = Printer(stream=io.StringIO(), stderr=io.StringIO())
        ns = parser().parse_args([])
        with Agent(
            self.config, store=self.db, route=self.config.route(backend="demo"), options=options
        ) as a:
            a.start()
            cli = Terminal(a, printer, ns)
            for name in (
                "help",
                "status",
                "usage",
                "context",
                "sessions",
                "tasks",
                "tools",
                "agents",
                "models",
                "ide",
                "hooks",
                "permissions",
                "memory",
                "config",
                "notifications",
                "mcp",
                "artifacts",
                "keybindings",
                "skills",
                "workflows",
                "timers",
                "list-agents",
                "plugin",
                "statusline",
                "doctor",
                "insights",
            ):
                self.assertIsNotNone(cli.execute("/" + name), name)
            cli.execute("/rename a")
            sid = a.sid
            cli.execute("demo query")
            self.assertEqual(cli.execute("/model"), "demo:demo")
            with self.assertRaisesRegex(KisoError, "History transfer"):
                cli.execute("/model openai:gpt-4.1")
            self.assertEqual(cli.execute("/model"), "demo:demo")
            confirmations = []
            a.approve = lambda name, data, context: confirmations.append(name) or True
            cli.execute("/model openai:gpt-4.1")
            self.assertEqual(confirmations, ["ShareHistory"])
            self.assertEqual(a.engine.route.backend, "openai")
            cli.execute("/model ollama:local:tag")
            self.assertEqual(a.engine.route.model, "local:tag")
            cli.execute("/backend demo")
            self.assertEqual(cli.execute("/effort high"), "high")
            self.assertEqual(cli.execute("/autocompact 3000"), "3000")
            cli.execute("/output-style Explanatory")
            cli.execute("/permissions allow Bash(pwd)")
            self.assertIn(str(self.root), cli.execute("!pwd"))
            cli.execute("/plan")
            self.assertEqual(a.policy.mode, "plan")
            cli.execute("/mode default")
            cli.execute("/sandbox on")
            cli.execute("/sandbox off")
            cli.execute("/task item")
            self.assertEqual(len(a.tasks.all()), 1)
            timer = cli.execute("/loop 10m test")
            self.assertEqual(cli.execute("/stop " + timer["id"])["prompt"], "test")
            cli.execute("/memory note")
            self.assertIn("note", a.memory.read())
            cli.execute("/compact")
            cli.execute("/branch b")
            self.assertNotEqual(a.sid, sid)
            cli.execute("/clear")
            cli.execute("/resume a")
            self.assertEqual(a.sid, sid)
            cli.execute("/reload-plugins")
            self.assertIn("/status ", [cli._completion("/stat", i) for i in range(4)])
            with self.assertRaises(KisoError):
                cli.execute("/unknown")
            with patch("builtins.input", side_effect=["/theme blue", "/focus", "/debug", "/exit"]):
                self.assertEqual(cli.run(), 0)

    def test_stdio_permission_control(self):
        requests = queue.Queue()
        response = []

        class Pipe:
            def __iter__(self):
                while True:
                    value = requests.get(timeout=4)
                    if value is None:
                        return
                    yield dumps(value)

        class Sink:
            def write(self, text):
                if not text.strip():
                    return
                event = json.loads(text)
                response.append(event)
                if event["type"] == "control_request":
                    requests.put(
                        {
                            "type": "control_response",
                            "response": {
                                "subtype": "success",
                                "request_id": event["request_id"],
                                "response": {"behavior": "allow"},
                            },
                        }
                    )
                if event["type"] == "result":
                    requests.put(None)

            def flush(self):
                pass

        calls = [Reply(calls=[Call("Write", {"file_path": "ok", "content": "written"})]), "done"]
        p = Printer("stream-json", partial=True, stream=Sink())
        with Agent(self.config, provider=Script(calls), store=self.db, emit=p) as a:
            host = StreamHost(a, p, Pipe())
            a.approve = host.request
            requests.put({"type": "user", "message": {"role": "user", "content": "work"}})
            self.assertEqual(host.run(), 0)
        self.assertEqual((self.root / "ok").read_text(), "written")
        events = [e["event"] for e in response if e["type"] == "stream_event"]
        self.assertTrue(any(e.get("delta", {}).get("type") == "input_json_delta" for e in events))
        self.assertEqual(response[-1]["type"], "result")
