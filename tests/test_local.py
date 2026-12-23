import contextlib
import io
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

from kiso import Agent, Options
from kiso.cli import main, make_route, parser
from kiso.commands import Terminal
from kiso.io import Printer
from kiso.util import KisoError

from .test_core import Fixture


class LocalCommands(Fixture):
    def terminal(self):
        agent = Agent(
            self.config,
            route=self.config.route(backend="demo"),
            store=self.db,
            options=Options(interactive=True),
        )
        self.addCleanup(agent.close)
        agent.start()
        t = Terminal(agent, Printer(stream=io.StringIO()), parser().parse_args([]))
        t.dialog = lambda _: True
        return t

    def test_lookup_and_nested_filters(self):
        t = self.terminal()
        self.assertIn("--plan-model", t.execute("/help モデル"))
        self.assertIn("/usage", t.execute("/? /cost"))
        self.assertIn("file_path", t.execute("/help Edit"))
        self.assertIn("検索", t.execute("/help"))
        self.assertEqual(t.execute("/agents lead")["members"][0]["name"], "lead")
        self.assertEqual(t.execute("/list-agents unknown")["members"], [])
        t.execute("/task Review chapter 1")
        t.execute("/task Review chapter 2")
        t.execute("/loop 5m review timer")
        self.assertEqual(len(t.execute("/tasks REVIEW")["tasks"]), 2)
        self.assertEqual(len(t.execute("/tasks chapter 2")["tasks"]), 1)
        self.assertEqual(len(t.execute("/tasks review")["timers"]), 1)
        t.a.config.data.update({"language": "test", "apiKey": "secret-token"})
        self.assertEqual(t.execute("/config lang")["settings"], {"language": "test"})
        self.assertNotIn("secret-token", str(t.execute("/config api")))
        self.assertEqual(t.execute("/config secret-token")["settings"], {})
        t.a.config.data.update(
            {
                "profiles": {
                    "ok": {"backend": "openai", "model": "one"},
                    "hidden": {"backend": "openai", "model": "two"},
                },
                "deniedModels": ["two"],
            }
        )
        self.assertEqual(t.execute("/rate-limit-options")["profiles"], ["ok"])

    def test_mcp_toggles_leave_the_original_configuration_intact(self):
        t = self.terminal()
        cfg = {
            "command": sys.executable,
            "args": [str(Path(__file__).with_name("rpc_fixture.py")), "mcp"],
            "disabled": True,
        }
        t.a.mcp.servers["test"] = cfg
        with self.assertRaisesRegex(KisoError, "Unknown MCP server"):
            t.execute("/mcp disable nonexistent")
        self.assertEqual(t.execute("/mcp enable test")["test"]["status"], "connected")
        self.assertTrue(cfg["disabled"])
        t.a.mcp.servers["broken"] = {"command": str(self.root / "missing")}
        result = t.execute("/mcp reconnect all")
        self.assertEqual(result["broken"]["status"], "error")
        self.assertEqual(result["test"]["status"], "connected")
        self.assertEqual(t.execute("/mcp disable all")["test"]["status"], "disabled")
        self.assertFalse(t.a.mcp.clients)

    def test_resume_veto_preserves_session_identity_and_route(self):
        t = self.terminal()
        a = t.a
        t.execute("/rename original")
        t.execute("stored message")
        original, adapter = a.sid, a.engine.provider
        other = self.db.new(self.root, name="other")
        self.db.update(other, **self.config.route("demo:other").metadata())
        a.hooks.shell_env["TEST_SCOPED_VALUE"] = "1"
        ends = []
        blocked = True

        def veto(event):
            if blocked:
                return {"decision": "block", "reason": "no switch"}

        a.on("SessionEnd", lambda e: ends.append(e["session_id"]))
        a.on("PreModelSwitch", veto)
        with self.assertRaisesRegex(KisoError, "no switch"):
            t.execute("/resume other")
        self.assertEqual(ends, [])
        self.assertEqual({a.sid, a.tasks.sid, a.hooks.sid, a.shell.sid}, {original})
        self.assertEqual(a.hooks.shell_env["TEST_SCOPED_VALUE"], "1")
        self.assertIs(a.engine.provider, adapter)
        self.assertFalse(self.db.history(other))
        blocked = False
        t.execute("/resume other")
        self.assertEqual(ends, [original])
        self.assertEqual({a.sid, a.tasks.sid, a.hooks.sid, a.shell.sid}, {other})
        self.assertFalse(a.hooks.shell_env)
        self.assertEqual(a.engine.route.name, "demo:other")
        self.assertEqual(self.db.info(original)["meta"]["route"], "demo:demo")
        self.assertEqual(self.db.info(other)["meta"]["route"], "demo:other")
        t.execute("/resume original")
        self.assertEqual(a.engine.route.name, "demo:demo")
        self.assertEqual(a.sid, original)

    def test_missing_saved_worktree_keeps_the_current_scope(self):
        t = self.terminal()
        a = t.a
        owned = self.root / ".kiso/worktrees/one"
        owned.mkdir(parents=True)
        (owned / ".git").write_text("gitdir: dummy")
        a.restore_worktree({"worktree": str(owned)})
        with self.assertRaisesRegex(KisoError, "unavailable"):
            a.restore_worktree({"worktree": str(self.root / "stale")})
        self.assertEqual((a.worktree, a.policy.cwd, a.policy.root), (owned, owned, owned))
        self.assertEqual(a.policy.roots, [owned])
        a.restore_worktree({})
        self.assertEqual(a.policy.root, self.root)

    def test_local_diagnostics(self):
        t = self.terminal()
        t.a.query("DO NOT EXPORT HISTORY")
        report = t.execute("/bug bug report")
        self.assertFalse(report["sent"])
        file = Path(report["local_file"])
        self.assertNotIn("DO NOT EXPORT HISTORY", file.read_text())
        if os.name == "posix":
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        self.assertIn(
            "tracked_types", json.loads(Path(t.execute("/heapdump")["local_file"]).read_text())
        )
        t.dialog = lambda _: False
        self.assertEqual(t.execute("/feedback hello"), "Cancelled")
        self.assertIn("lessons", t.execute("/powerup"))
        self.assertIn("/model", t.execute("/powerup models")["try"])
        self.assertEqual(t.execute("/project alpha")["local_project"], "alpha")
        self.assertIsNone(t.execute("/project clear")["local_project"])
        self.assertEqual(t.execute("/rate-limit-options")["active"], "demo:demo")
        self.assertIn("classifier_enabled", t.execute("/auto-mode-setup"))
        t.dialog = lambda _: True
        self.assertEqual(
            t.execute("/auto-mode-setup local repository")["environment"], ["local repository"]
        )

    def test_setup(self):
        t = self.terminal()
        self.assertIn("usage", t.execute("/setup-bedrock"))
        new = t.execute("/setup-bedrock work us-west-2 us.anthropic.claude-sonnet-4-6")
        self.assertTrue(new["saved"])
        self.assertIn("us-west-2", new["endpoint"])
        with self.assertRaises(KisoError):
            t.execute("/setup-vertex work us central model")
        t.dialog = lambda _: False
        v = t.execute("/setup-vertex gc global sandbox-project claude-sonnet-4-6")
        self.assertIn("sandbox-project", v["endpoint"])
        self.assertFalse(v["saved"])
        saved = json.loads((self.home / "settings.json").read_text())["profiles"]
        self.assertEqual(list(saved), ["work"])
        self.assertIn("gc", self.config.data["profiles"])
        with self.assertRaises(KisoError):
            t.execute("/setup-vertex invalid")
        with self.assertRaises(KisoError):
            t.execute("/login key-in-prompt-not-accepted")

    def test_login_logout(self):
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": ""}),
            patch.object(sys.stdin, "isatty", return_value=True),
        ):
            t = self.terminal()
            t.execute("/model openai:gpt-4.1")
            with patch("getpass.getpass", return_value="fake-local-value"):
                t.execute("/login")
            self.assertEqual(t.a.engine.route.key, "fake-local-value")
            t.execute("/logout")
            self.assertFalse(t.a.engine.route.key)
            self.assertEqual(json.loads((self.home / "credentials.json").read_text()), {})

    def test_voice_and_transcript_approval(self):
        t = self.terminal()
        calls = []
        t.a.query = lambda prompt, manual=False: calls.append((prompt, manual))
        self.config.data["voiceCommand"] = [sys.executable, "-I", "-S", "-c", "print('/status')"]
        approvals = iter([True, False, True, True])
        t.dialog = lambda _: next(approvals)
        self.assertIn("discarded", t.execute("/voice"))
        self.assertFalse(calls)
        t.execute("/voice once")
        self.assertEqual(calls, [("/status", False)])
        t.execute("/voice off")
        self.assertIn("off", t.execute("/voice"))
        with self.assertRaises(KisoError):
            t.execute("/voice hold")

    def test_session_schedule_and_restart(self):
        t = self.terminal()
        item = t.execute('/schedule add "0 9 * * 1" check')
        self.assertIn(item, t.execute("/schedule list"))
        key = item["id"]
        self.assertEqual(t.execute("/schedule update " + key + " new")["prompt"], "new")
        with self.assertRaises(KisoError):
            t.execute("/restart")
        t.execute("/schedule run " + key)
        t.execute("/schedule cancel " + key)
        self.assertEqual(t.execute("/schedule"), [])
        self.assertIn(t.a.sid, t.execute("/restart"))
        self.assertEqual(t.ns.restart, t.a.sid)
        with self.assertRaises(KisoError):
            t.execute("/schedule create")

    def test_account_labels(self):
        profile = {"backend": "openai", "model": "gpt-4.1", "accountId": "client-one"}
        self.config.data["profiles"] = {"gateway": profile}
        ns = parser().parse_args([])
        prev = self.config.route(backend="gateway").metadata()
        self.config.data["profiles"]["gateway"] = {**profile, "accountId": "client-two"}
        with self.assertRaisesRegex(KisoError, "accountId"):
            make_route(self.config, ns, prev)
        ns.allow_account_switch = True
        self.assertEqual(make_route(self.config, ns, prev).metadata()["account_id"], "client-two")
        self.config.data["profiles"]["gateway"]["baseUrl"] = "https://example.invalid"
        with self.assertRaisesRegex(KisoError, "endpoint"):
            make_route(self.config, ns, prev)

    def test_host_flags(self):
        with patch.dict(
            os.environ,
            {
                "CLAUDE_CODE_USE_BEDROCK": "1",
                "CLAUDE_CODE_USE_VERTEX": "0",
                "CLAUDE_CODE_USE_FOUNDRY": "0",
                "KISO_BACKEND": "",
            },
        ):
            self.assertEqual(self.config.route().backend, "bedrock")
            self.assertEqual(self.config.route(model="demo:offline").backend, "demo")
            self.assertEqual(self.config.route(backend="ollama").backend, "ollama")
            with (
                patch.dict(os.environ, {"CLAUDE_CODE_USE_VERTEX": "1"}),
                self.assertRaises(KisoError),
            ):
                self.config.route()

    def test_reload_actual_session(self):
        out = io.StringIO()
        inputs = iter(["testing", "/restart", "second", "/exit"])
        with (
            patch.object(sys.stdin, "isatty", return_value=True),
            contextlib.redirect_stdout(out),
            patch("builtins.input", side_effect=lambda _: next(inputs)),
            patch.object(Terminal, "_setup"),
        ):
            self.assertEqual(
                main(
                    [
                        "--demo",
                        "--bare",
                        "--home",
                        str(self.home),
                        "--cwd",
                        str(self.root),
                        "--name",
                        "saved",
                        "--tools",
                        "",
                    ]
                ),
                0,
            )
        sid = self.db.resolve(self.root, "saved")
        self.assertEqual(
            [m.text for m in self.db.history(sid) if m.role == "user"], ["testing", "second"]
        )
        self.assertIn("Reloading settings", out.getvalue())
