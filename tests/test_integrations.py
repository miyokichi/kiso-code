import contextlib
import io
import json
import sys
from pathlib import Path

from kiso import Agent, Call
from kiso.cli import configuration, main, make_options, parser
from kiso.commands import info_command
from kiso.extensions import Extensions
from kiso.importer import slash
from kiso.integrations import connect
from kiso.util import KisoError, dumps

from .test_core import Fixture
from .test_rpc import PEER, SERVER


class TestImporter(Fixture):
    def populate(self, relative, content):
        p = self.root / relative
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)

    def test_dry_run_and_disabled_servers(self):
        self.populate("AGENTS.md", "Project guidance")
        self.populate(
            ".codex/config.toml",
            '[mcp_servers.helper]\ncommand="hlp"\nargs=["read"]\n'
            '[mcp_servers.helper.env]\nCUSTOM="do-not-import"\n'
            '[mcp_servers.other]\nurl="https://example.org/mcp"\nbearer_token_env_var="MCP_SECRET"\n'
            '[mcp_servers.unwanted]\ncommand="other"\nargs=["--password","do-not-import"]\n',
        )
        self.populate(".codex/agents/critic.toml", 'developer_instructions="Review tests"')
        self.populate(
            ".agents/skills/hello/SKILL.md", "---\nhooks: {}\nallowed-tools: Bash\n---\nHi !`date`"
        )
        self.populate(".gemini/commands/hello.toml", 'prompt="Say {{args}}"')
        self.populate(".cursor/rules/app.mdc", "Use tests.")
        self.populate(".claude/commands/local.md", "Check")
        outside = self.home / "outside"
        outside.write_text("do-not-import")
        (self.root / ".claude/commands/linked.md").symlink_to(outside)
        result = slash(self.config, "--dry-run --include-mcp")
        self.assertFalse(result["applied"])
        self.assertFalse((self.home / "imports").exists())
        self.assertIn("codex-helper", result["disabled_servers"])
        self.assertFalse("codex-unwanted" in result["disabled_servers"])
        result = slash(self.config, "--yes --include-mcp")
        path = Path(result["plugin_dir"])
        self.assertFalse(result["active"])
        for p in path.rglob("*"):
            if p.is_file():
                self.assertNotIn("do-not-import", p.read_text())
        ext = Extensions(self.config, self.policy, plugin_dirs=[path])
        self.addCleanup(ext.close)
        self.assertEqual(len(ext.mcp), 2)
        self.assertTrue(all(v["disabled"] for v in ext.mcp.values()))
        self.assertIn(path.name + ":cursor-rule-app", ext.skills)
        self.assertIn(path.name + ":codex-critic", ext.agents)
        skill = ext.skills[path.name + ":codex-hello"]
        self.assertNotIn("allowed-tools", skill.meta)
        self.assertNotIn("!`", skill.body)
        self.assertTrue(skill.meta["disable-model-invocation"])
        self.assertIn("$ARGUMENTS", ext.skills[path.name + ":gemini-hello"].body)
        self.assertIn(path.name + ":claude-local", ext.skills)

    def test_cli_and_bad_options(self):
        self.populate("GEMINI.md", "Use consistent code")
        for prefix in (
            ["import", "gemini", "--dry-run"],
            ["-p", "--demo", "/import gemini --dry-run"],
        ):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(
                    main([*prefix, "--cwd", str(self.root), "--home", str(self.home)]), 0
                )
            self.assertIn("commands/gemini-instructions.md", json.loads(output.getvalue())["files"])
        with self.assertRaises(KisoError):
            slash(self.config, "--bogus")
        with self.assertRaises(KisoError):
            slash(self.config, "cursor --yes --dry-run")


class TestIntegrations(Fixture):
    def options(self, *args, settings):
        ns = parser().parse_args(
            [
                "--cwd",
                str(self.root),
                "--home",
                str(self.home),
                "--demo",
                "--settings",
                dumps(settings),
                *args,
            ]
        )
        c = configuration(ns)
        return c, make_options(c, ns, True)

    def test_chrome_bridge(self):
        settings = {
            "mcpServers": {"browser": {**SERVER, "integration": "chrome", "disabled": True}}
        }
        c, opts = self.options(
            "--chrome",
            "--dangerously-load-development-channels",
            "server:browser",
            settings=settings,
        )
        with Agent(c, options=opts, store=self.db) as a:
            a.start()
            self.assertEqual(opts.channels, ["browser"])
            self.assertEqual(info_command(a, "chrome")()["mcp"]["browser"]["status"], "connected")
            self.assertIn("browser", a.runner.call(Call("ListConnectors", {})).text)
            connect(a, "chrome", "disable")
            self.assertFalse(a.mcp.clients)
            connect(a, "chrome", "enable")
            self.assertIn("mcp__browser__echo", a.runner.available())
        c, opts = self.options("--no-chrome", settings=settings)
        with Agent(c, options=opts, store=self.db) as a:
            a.start()
            self.assertNotIn("browser", a.mcp.servers)
            with self.assertRaises(KisoError):
                connect(a, "chrome")
        with self.assertRaises(KisoError):
            self.options("--chrome", "--restricted", settings=settings)

    def test_ide_language_server(self):
        cfg = {
            "lspServers": {
                "one": {
                    "command": sys.executable,
                    "args": [str(PEER), "lsp"],
                    "extensionToLanguage": {".py": "python"},
                }
            }
        }
        c, opts = self.options("--ide", settings=cfg)
        with Agent(c, options=opts, store=self.db) as a:
            a.start()
            self.assertIn("one", a.languages.clients)
            self.assertEqual(connect(a, "ide", "disable")["running"], [])
            connect(a, "ide", "reconnect")
            self.assertIn("one", a.languages.clients)
        c, opts = self.options("--ide", settings={})
        with Agent(c, options=opts, store=self.db) as a, self.assertRaises(KisoError):
            a.start()

    def test_proposal_gate_and_registry(self):
        cfg = {
            "connectorRegistry": {
                "books": {"description": "Search libraries", "command": "not-public"}
            }
        }
        c, opts = self.options(settings=cfg)
        with Agent(c, options=opts, store=self.db) as a:
            a.start()

            def perform(name, **args):
                out = a.runner.call(Call(name, args))
                self.assertFalse(out.error, out.text)
                return json.loads(out.text)

            self.assertEqual(
                perform("SearchMcpRegistry", query="lib"), {"books": "Search libraries"}
            )
            suggestion = perform("SuggestConnectors", names=["books"], reason="For primary sources")
            self.assertFalse(suggestion["installed"])
            self.assertFalse(a.mcp.servers)
            a.proposals.command("dismiss " + suggestion["id"], None)
            self.assertFalse(a.proposals.items)
            args = {
                "name": "local-check",
                "description": "Checklist",
                "instructions": "List local test commands",
            }
            proposal = json.loads(a.runner.call(Call("propose_skills", args)).text)
            key = proposal["id"]
            self.assertNotIn("local-check", a.extensions.skills)
            action = "save " + key
            self.assertEqual(a.proposals.command(action, lambda _: False), "Cancelled")
            self.assertNotIn("local-check", a.extensions.skills)
            p = Path(a.proposals.command(action, lambda _: True))
            self.assertTrue(p.exists())
            self.assertNotIn("local-check", a.extensions.available())
            self.assertIn("local-check", a.extensions.available(manual=True))
            self.assertTrue(
                a.runner.call(Call("propose_skills", dict(args, instructions="!`foo`"))).error
            )
            self.assertTrue(
                a.runner.call(
                    Call("SuggestConnectors", {"names": ["unknown"], "reason": "bad"})
                ).error
            )
