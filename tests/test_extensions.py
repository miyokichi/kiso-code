import shutil
import sys
import unittest
import zipfile

from kiso.agent import Agent, Options
from kiso.config import Config
from kiso.extensions import Extensions
from kiso.hooks import Hooks
from kiso.jobs import Jobs, Shell, run_process
from kiso.markdown import Document, frontmatter
from kiso.memory import Memory
from kiso.permissions import Policy
from kiso.providers import Script
from kiso.schedule import Timers, cron_next, interval
from kiso.types import Call
from kiso.util import KisoError
from tests.test_core import Fixture


class TestExtensions(Fixture):
    def put(self, path, text):
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def test_frontmatter(self):
        raw = """---
description: >
  one
  two
tools: [Read, Bash(git status *)]
disable-model-invocation: true
hooks:
  PreToolUse:
    - matcher: Bash
      hooks:
        - type: command
          command: 'exit 2'
---
Body
"""
        meta, text = frontmatter(raw)
        self.assertEqual(text, "Body\n")
        self.assertEqual(meta["tools"], ["Read", "Bash(git status *)"])
        self.assertTrue(meta["disable-model-invocation"])
        self.assertEqual(meta["description"], "one two")
        self.assertEqual(meta["hooks"]["PreToolUse"][0]["hooks"][0]["command"], "exit 2")
        self.assertEqual(frontmatter("plain"), ({}, "plain"))

    def test_interpolate(self):
        doc = Document(
            "review",
            "$ARGUMENTS[1] then $0 and $topic for $" + "{CLAUDE_SESSION_ID}",
            {"arguments": ["a", "topic"]},
        )
        self.assertEqual(
            doc.expand('one "two words"', root=self.root, home=self.home, session_id="xx"),
            "two words then one and two words for xx",
        )
        doc = Document("cmd", "$ARGUMENTS")
        self.assertIn(
            "!`test`", doc.expand("!`test`", root=self.root, home=self.home, session_id="x")
        )

    def test_hierarchical_memory(self):
        self.config.data["instructionFiles"] = "claude-md-and-agents-md"
        self.put("CLAUDE.md", "@notes.md\n@.env\n@../user/credentials.json")
        self.put("notes.md", "root guidance\n@CLAUDE.md")
        self.put(".env", "secret")
        self.put("src/AGENTS.md", "nested")
        self.put("src/a.py", "test")
        self.put(".claude/rules/lang.md", "---\npaths:\n  - 'src/**/*.py'\n---\npython-specific")
        mem = Memory(self.config, self.policy)
        self.assertIn("root guidance", mem.start())
        self.assertNotIn("secret", mem.context())
        self.assertNotIn("nested", mem.context())
        self.assertNotIn("python-specific", mem.context())
        mem.on_file(self.root / "src/a.py")
        self.assertIn("python-specific", mem.context())
        self.assertIn("nested", mem.context())
        mem.write("Remember this")
        self.assertIn("Remember this", mem.context())

    def test_instruction_precedence(self):
        self.put("CLAUDE.md", "root")
        self.put("AGENTS.md", "secondary text")
        self.assertNotIn("secondary text", Memory(self.config, self.policy).start())
        self.config.data["pluginConfigs"] = {
            "cc-plugin-agents-md@builtin": {
                "options": {"instructionFiles": "claude-md-and-agents-md"}
            }
        }
        self.assertIn("secondary text", Memory(self.config, self.policy).start())
        self.config.data["claudeMdExcludes"] = ["AGENTS.md"]
        self.assertNotIn("secondary text", Memory(self.config, self.policy).start())

    def test_skill_metadata(self):
        self.put(
            ".claude/skills/lint/SKILL.md",
            "---\ndescription: test\narguments: [file]\n---\nLint $file",
        )
        self.put(".claude/commands/deploy.md", "---\ndisable-model-invocation: true\n---\nDeploy")
        self.put(".kiso/agents/QA.md", "---\nname: QA\ntools: [Read, Glob]\n---\nreview")
        self.put(".kiso/output-styles/brief.md", "Very short")
        p = Script(["done"])
        with Agent(self.config, provider=p, store=self.db, options=Options(style="brief")) as a:
            self.assertNotIn("deploy", a.extensions.available())
            self.assertIn("deploy", a.extensions.available(manual=True))
            self.assertIn("QA", a.extensions.agents)
            a.query("/lint abc.py")
            self.assertIn("Lint abc.py", p.requests[0].messages[-1].text)
            self.assertIn("Very short", p.requests[0].system)

    def test_untrusted_skill_no_exec(self):
        self.put(".claude/commands/try.md", "!`touch owned`")
        p = Script(["done"])
        with Agent(
            self.config, provider=p, store=self.db, policy=Policy(self.config, allow=["Bash"])
        ) as a:
            self.assertTrue(a.query("/try").is_error)
            self.assertFalse((self.root / "owned").exists())

    def test_trusted_skill_and_hook(self):
        self.put(
            ".claude/commands/test.md", "---\nallowed-tools: Bash(printf *)\n---\n!`printf hello`"
        )
        c = Config.load(self.root, home=self.home, trust=True)
        p = Script(["done"])
        with Agent(c, provider=p, store=self.db) as a:
            self.assertFalse(a.query("/test").is_error)
            self.assertIn("hello", p.requests[0].messages[-1].text)
            self.assertFalse(a.runner.extra_allow)
            self.assertTrue(a.runner.call(Call("Bash", {"command": "printf hello"})).error)

    def test_plugin_local_and_zip(self):
        root = self.root / "plugin"
        self.put("plugin/.claude-plugin/plugin.json", '{"name":"demo"}')
        self.put("plugin/skills/one/SKILL.md", "Run")
        self.put("plugin/hooks/hooks.json", '{"hooks":{"SessionStart":[]}}')
        self.put("plugin/.mcp.json", '{"mcpServers":{"test":{"command":"python3"}}}')
        ext = Extensions(self.config, self.policy, plugin_dirs=[root])
        self.assertIn("demo:one", ext.skills)
        self.assertIn("SessionStart", ext.hooks)
        self.assertIn("demo_test", ext.mcp)
        ext.close()
        archive = self.root / "test.zip"
        with zipfile.ZipFile(archive, "w") as z:
            for path in root.rglob("*"):
                if path.is_file():
                    z.write(path, path.relative_to(self.root))
        ext = Extensions(self.config, self.policy, plugin_dirs=[archive])
        self.assertIn("demo:one", ext.skills)
        ext.close()
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("../bad", "no")
        with self.assertRaises(KisoError):
            Extensions(self.config, self.policy, plugin_dirs=[archive])

    def test_hook_exec_json(self):
        cmd = """import json,sys
d=json.load(sys.stdin)
assert d['tool_name']=='Write'
print('logging',file=sys.stderr)
print(json.dumps({'hookSpecificOutput':{'permissionDecision':'deny','permissionDecisionReason':'blocked'}}))
"""
        spec = {"type": "command", "command": sys.executable, "args": ["-c", cmd]}
        hooks = Hooks(
            self.config,
            self.policy,
            self.sid,
            Jobs(),
            lambda e: None,
            {"PreToolUse": [{"matcher": "Edit|Write", "hooks": [spec]}]},
        )
        self.assertFalse(hooks.fire("PreToolUse", "Read", tool_name="Read").blocked)
        check = hooks.fire("PreToolUse", "Write", tool_name="Write", tool_input={})
        self.assertTrue(check.blocked)
        self.assertEqual(check.reason, "blocked")

    def test_command_block(self):
        hook = {
            "PreToolUse": [
                {
                    "matcher": "Write",
                    "hooks": [{"type": "command", "command": "echo blocked >&2; exit 2"}],
                }
            ]
        }
        c = Config.load(self.root, home=self.home, settings={"hooks": hook})
        with Agent(
            c, provider=Script([]), store=self.db, policy=Policy(c, mode="acceptEdits")
        ) as a:
            result = a.runner.call(Call("Write", {"file_path": "f", "content": "f"}))
            self.assertIn("blocked", result.text)
            self.assertFalse((self.root / "f").exists())

    def test_process_limits(self):
        code, out = run_process(
            [sys.executable, "-c", "print('a'*200000)"],
            env={},
            cwd=self.root,
            timeout=2,
            limit=1024,
        )
        self.assertEqual(code, 0)
        self.assertLess(len(out), 1200)
        self.assertIn("omitted", out)
        with self.assertRaisesRegex(KisoError, "timed out"):
            run_process(
                [sys.executable, "-c", "import time; time.sleep(5)"],
                env={},
                cwd=self.root,
                timeout=0.08,
            )

    @unittest.skipUnless(shutil.which("bash"), "bash required")
    def test_jobs(self):
        jobs = Jobs()
        command = Shell(self.config, self.policy, jobs, self.sid)
        self.addCleanup(jobs.close)
        job = command.run("Monitor", {"command": "printf 'first\\nsecond\\n'"})
        out = jobs.get(self.sid, job.details["task_id"]).wait(2)
        self.assertIn("first", out.text)
        self.assertEqual(
            [n["line"] for n in jobs.notices(self.sid) if "line" in n], ["first", "second"]
        )
        job = command.run("Bash", {"command": "sleep 60", "run_in_background": True})
        self.assertEqual(jobs.stop(self.sid, job.details["task_id"])["status"], "stopped")

    def test_schedule(self):
        self.assertEqual(interval("2h"), 7200)
        timers = Timers()
        first = timers.add("a", seconds=2, now=100)
        timers.add("b", seconds=1, now=100, recurring=False)
        self.assertEqual(timers.due(101)[0]["prompt"], "b")
        self.assertEqual(timers.due(105)[0]["prompt"], "a")
        self.assertEqual(first["next"], 107)
        self.assertEqual(len(timers.items), 1)
        self.assertEqual(cron_next("* * * * *", 121), 180)
        with self.assertRaises(KisoError):
            cron_next("100 * * * *", 0)

    @unittest.skipUnless(shutil.which("node"), "Node is optional")
    def test_js_tool_gate(self):
        import subprocess

        node = subprocess.run(
            ["node", "--permission", "--version"], check=False, capture_output=True
        )
        if node.returncode:
            self.skipTest("Need a Node version with --permission")
        self.put("sample.txt", "hi")
        c = Config.load(self.root, home=self.home, settings={"codeMode": True})
        with Agent(
            c, provider=Script([]), store=self.db, policy=Policy(c, allow=["REPL"], deny=["Write"])
        ) as a:
            output = a.runner.call(
                Call("REPL", {"code": "state.step = 1; return await read('sample.txt')"})
            )
            self.assertIn("hi", output.text)
            self.assertEqual(output.details["nested_calls"], 1)
            self.assertEqual(a.runner.call(Call("REPL", {"code": "return state.step+1"})).text, "2")
            denied = a.runner.call(Call("REPL", {"code": "await write('oops', 'no')"}))
            self.assertTrue(denied.error)
            self.assertFalse((self.root / "oops").exists())
            timeout = a.runner.call(Call("REPL", {"code": "while(true){}", "timeout": 200}))
            self.assertTrue(timeout.error)

    def test_restricted(self):
        c = Config.load(self.root, home=self.home, restricted=True, settings={"codeMode": True})
        with Agent(c, provider=Script([]), store=self.db, policy=Policy(c, allow=["*"])) as a:
            for name in ("Bash", "REPL", "WebFetch", "Monitor", "LSP", "PowerShell", "Workflow"):
                self.assertNotIn(name, a.runner.available())
            self.assertIn("Read", a.runner.available())


class TestWatch(Fixture):
    def test_file_watches_between_queries(self):
        script = Script(["first", "second", "third"])
        events = []
        p = self.root / "external.txt"
        with Agent(self.config, provider=script, store=self.db) as a:
            a.on("SessionStart", lambda _: {"hookSpecificOutput": {"watchPaths": [str(p)]}})
            a.on("FileChanged", lambda e: events.append(e))
            a.start()
            p.write_text("abc")
            self.assertFalse(a.query("notice").is_error)
            p.write_text("new contents")
            a.query("notice")
            p.unlink()
            a.query("notice")
        self.assertEqual([e["event"] for e in events], ["add", "change", "unlink"])
        self.assertEqual([e["file_path"] for e in events], [str(p)] * 3)

    def test_block_or_reload_skills(self):
        folder = self.root / ".kiso/commands"
        folder.mkdir(parents=True)
        p = folder / "qa.md"
        p.write_text("first")
        c = Config.load(self.root, home=self.home)
        events = []
        allowed = False

        def change(e):
            events.append(e)
            return {} if allowed else {"decision": "block", "reason": "review it"}

        with Agent(c, provider=Script(["ok"] * 4), store=self.db) as a:
            a.on("ConfigChange", change)
            a.start()
            self.assertEqual(a.extensions.skills["qa"].body, "first")
            p.write_text("blocked")
            a.query("/qa")
            self.assertEqual(events[-1]["source"], "skills")
            self.assertEqual(a.extensions.skills["qa"].body, "first")
            allowed = True
            p.write_text("accepted")
            a.query("/qa")
            self.assertEqual(a.extensions.skills["qa"].body, "accepted")
            p.unlink()
            a.query("ready")
            self.assertNotIn("qa", a.extensions.skills)
            (folder.parent / "settings.json").write_text('{"permissions":{"allow":["Bash"]}}')
            a.query("ready")
            self.assertEqual(events[-1]["source"], "project_settings")
            self.assertTrue(a.watch.dirty)
            self.assertEqual(a.policy.decision("Bash", {"command": "whatever"}).action, "ask")

    @unittest.skipUnless(shutil.which("bash"), "Bash required")
    def test_environment_persistence_and_reset(self):
        self.config.data["hooks"] = {
            "SessionStart": [
                {"command": """echo "export SAMPLE='in session'" >> "$CLAUDE_ENV_FILE" """}
            ],
            "FileChanged": [
                {
                    "matcher": "config.ini",
                    "hooks": [
                        {
                            "type": "command",
                            "command": """echo 'export SAMPLE=updated' >> "$CLAUDE_ENV_FILE" """,
                        }
                    ],
                }
            ],
        }
        with Agent(
            self.config,
            store=self.db,
            provider=Script(["ok"]),
            policy=Policy(self.config, allow=["Bash"]),
        ) as a:
            a.start()

            def shell(s):
                return a.runner.call(Call("Bash", {"command": s})).text

            self.assertIn("in session", shell('echo "$SAMPLE"'))
            shell("touch config.ini")
            self.assertIn("updated", shell('echo "$SAMPLE"'))
            (self.root / "nested").mkdir()
            a.chdir("nested")
            self.assertNotIn("updated", shell('echo "$SAMPLE"'))

    def test_directory_added(self):
        dest = self.root.parent / "additional"
        dest.mkdir()
        events = []
        with Agent(self.config, store=self.db, provider=Script(["ok"])) as a:
            a.on("DirectoryAdded", lambda e: events.append(e))
            a.add_directory(dest)
            a.add_directory(dest)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["source"], "register_repo_root")
            self.assertEqual(a.policy.resolve(dest), dest)
            with self.assertRaises(KisoError):
                a.add_directory(self.home)
