"""Exercise the same typed operations used by the browser, including failure paths."""

import base64
import io
import os
import threading
import time
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from kiso.agent import Agent, Options
from kiso.config import Config
from kiso.dotenv import EnvFile, rewrite
from kiso.hooks import HookResult
from kiso.mcp import MCP, configs
from kiso.providers import ProviderError
from kiso.server import Control
from kiso.util import KisoError, dumps, load_json, save_json

from .test_core import Fixture
from .test_mcp_auth import Endpoint, Protocol
from .test_rpc import SERVER

CUSTOM = {
    "name": "sample",
    "backend": "openai",
    "model": "example:small",
    "baseUrl": "http://127.0.0.1:8000/v1",
    "create": True,
    "auth": "key",
    "apiKey": "test-api-value",
    "confirmed": True,
}
SKILL = {
    "name": "meeting",
    "create": True,
    "confirmed": True,
    "source": "---\ndescription: 会議後のメール\n---\n次の議事録を整える。$ARGUMENTS\n",
}


def archive(files):
    target = io.BytesIO()
    with zipfile.ZipFile(target, "w") as z:
        for name, content in files.items():
            z.writestr(name, content)
    return base64.b64encode(target.getvalue()).decode()


class PanelFixture(Fixture):
    def setUp(self):
        super().setUp()
        self.file = self.home / "settings.json"
        self.env = self.root / ".env"

    def start(self, data=None, options=None, **kw):
        self.finish()
        if data is not None:
            save_json(self.file, data)
        self.cfg = Config.load(self.root, home=self.home, **kw)
        self.agent = Agent(
            self.cfg, route=self.cfg.route(backend="demo"), store=self.db, options=options
        )
        self.control = Control(self.agent)
        self.agent.start()

    def finish(self):
        if getattr(self, "agent", None) is not None:
            self.control.close()
            self.agent.close()
            self.agent = None

    def tearDown(self):
        self.finish()
        super().tearDown()

    def view(self, section):
        return self.control.action("/api/settings", {"section": section})

    def run_op(self, section, op, **args):
        if "revision" not in args:
            args["revision"] = self.view(section)["revision"]
        return self.control.action("/api/settings", {"section": section, "op": op, **args})

    def row(self, section, name):
        return next(item for item in self.view(section)["items"] if item["name"] == name)


class TestPanelSettings(PanelFixture):
    def test_credential_never_roundtrips_mixed_files_and_restart(self):
        self.env.write_bytes(b"\xef\xbb\xbf# work\r\nOTHER=before\r\n")
        self.start({"extra": {"hidden": 1}})
        result = self.run_op("connections", "save", default=True, **CUSTOM)
        self.assertIn("KISO_PROFILE_", result["keyEnv"])
        self.assertTrue(self.env.read_bytes().startswith(b"\xef\xbb\xbf# work\r\nOTHER=before\r\n"))
        if os.name == "posix":
            self.assertEqual(self.env.stat().st_mode & 0o777, 0o600)
        self.assertEqual(load_json(self.file)["extra"], {"hidden": 1})
        self.assertEqual(self.cfg.route(backend="sample").key, CUSTOM["apiKey"])
        self.assertEqual(self.agent.engine.route.backend, "demo")
        for part in (
            result,
            self.view("connections"),
            self.control.state(),
            self.file.read_text(),
            self.control.since(0),
        ):
            self.assertNotIn(CUSTOM["apiKey"], str(part))
        self.assertIn("sample", self.control.choices)
        self.start()
        self.assertTrue(self.row("connections", "sample")["default"])
        self.assertEqual(self.cfg.route(backend="sample").model, "example:small")
        self.assertEqual(self.cfg.route(backend="sample").key, CUSTOM["apiKey"])
        self.control.action("/api/model", {"profile": "sample"})
        self.control.thread.join(3)
        self.assertEqual(self.agent.engine.route.label, "sample")
        with self.assertRaises(KisoError):
            self.run_op("connections", "delete", name="sample", confirmed=True)
        self.agent.switch_model(backend="demo")
        self.run_op("connections", "default", name="demo")
        self.run_op("connections", "delete", name="sample", deleteKey=True, confirmed=True)
        self.assertNotIn(result["keyEnv"], self.env.read_text())
        self.assertNotIn("sample", self.control.choices)

    def test_key_binding_does_not_follow_address_change_or_recreate(self):
        self.start()
        self.run_op("connections", "save", **CUSTOM)
        change = dict(
            CUSTOM, create=False, auth="keep", apiKey="", baseUrl="https://example.invalid"
        )
        with self.assertRaisesRegex(KisoError, "引き継げ"):
            self.run_op("connections", "save", **change)
        with self.assertRaisesRegex(KisoError, "独自 URL"):
            self.run_op("connections", "save", **{**change, "auth": "auto"})
        self.run_op("connections", "save", **{**change, "auth": "none"})
        self.assertEqual(self.cfg.route(backend="sample").key, "")
        self.run_op("connections", "delete", name="sample", confirmed=True)
        self.run_op("connections", "save", **{**change, "create": True, "auth": "none"})
        self.assertFalse(self.cfg.route(backend="sample").key)

    def test_model_listing_does_not_save_and_scrubs_errors_and_untrusted_ids(self):
        self.start({"deniedModels": ["blocked"]})
        with patch(
            "kiso.connection_settings.list_models",
            return_value={
                "models": [{"id": "demo:x"}, {"id": CUSTOM["apiKey"]}],
                "truncated": False,
            },
        ) as mock:
            result = self.run_op("connections", "probe", **CUSTOM)
            self.assertEqual(mock.call_args.args[0].key, CUSTOM["apiKey"])
            self.assertEqual(result["models"], ["demo:x"])
        with patch(
            "kiso.connection_settings.list_models",
            side_effect=ProviderError(CUSTOM["apiKey"], status=401),
        ):
            with self.assertRaisesRegex(KisoError, "認証に失敗") as error:
                self.run_op("connections", "probe", **CUSTOM)
            self.assertNotIn(CUSTOM["apiKey"], str(error.exception))
        self.assertFalse(self.env.exists())
        self.assertNotIn("profiles", load_json(self.file))

    def test_untrusted_fields_local_only_and_no_env(self):
        self.start(local_models_only=True, env_file=False)
        self.assertFalse(self.view("connections")["envFile"])
        with self.assertRaises(KisoError):
            self.run_op("connections", "save", **CUSTOM)
        for url in ("https://example.invalid", "http://user@127.0.0.1", "http://127.0.0.1/t?key=x"):
            with self.subTest(url=url), self.assertRaises(KisoError):
                self.run_op(
                    "connections", "save", **dict(CUSTOM, apiKey="", auth="none", baseUrl=url)
                )
        self.run_op(
            "connections",
            "save",
            **dict(
                CUSTOM,
                apiKey="",
                auth="none",
                apiKeyEnv="OTHER",
                apiKeyHelper="no",
                hooks={"probe": 1},
            ),
        )
        saved = load_json(self.file)["profiles"]["sample"]
        self.assertEqual(saved["apiKeyEnv"], "")
        self.assertNotIn("apiKeyHelper", saved)
        self.assertNotIn("hooks", saved)

    def test_cleared_endpoint_cannot_fall_back_to_a_vendor(self):
        self.start()
        with patch("kiso.connection_settings.list_models") as probe:
            for url in ("", "   ", "///"):
                for op in ("probe", "save"):
                    with self.subTest(url=url, op=op), self.assertRaisesRegex(KisoError, "URL"):
                        self.run_op("connections", op, **dict(CUSTOM, baseUrl=url))
            probe.assert_not_called()
        self.assertFalse(self.env.exists())
        self.assertFalse(self.file.exists())

    def test_vendor_and_cloud_presets(self):
        self.start()
        for kind in (
            "anthropic",
            "openai",
            "gemini",
            "responses",
            "ollama",
            "demo",
            "bedrock",
            "vertex",
            "foundry",
        ):
            data = {
                "name": "pick-" + kind,
                "backend": kind,
                "model": "my-model",
                "create": True,
                "auth": "none",
                "region": "us-east-1",
                "resource": "resource",
                "project": "my-cloud",
            }
            self.run_op("connections", "save", **data)
            self.assertEqual(self.cfg.route(backend=data["name"]).backend, kind)
        self.assertFalse(self.env.exists())

    def test_rotate_dedicated_key_and_guard_shared_key(self):
        self.env.write_text("OTHER=leave-alone\n")
        self.start()
        before = self.run_op("connections", "save", **CUSTOM)
        after = self.run_op(
            "connections",
            "save",
            **dict(
                CUSTOM,
                create=False,
                baseUrl="http://127.0.0.1:9000/v1",
                apiKey="new-test",
                deleteKey=True,
            ),
        )
        self.assertNotEqual(before["keyEnv"], after["keyEnv"])
        self.assertNotIn(CUSTOM["apiKey"], self.env.read_text())
        self.assertIn("OTHER=leave-alone", self.env.read_text())
        self.assertEqual(self.cfg.route(backend="sample").key, "new-test")
        cfg = load_json(self.file)
        cfg["profiles"]["another"] = dict(cfg["profiles"]["sample"])
        self.start(cfg)
        with self.assertRaisesRegex(KisoError, "共有"):
            self.run_op("connections", "delete", name="sample", confirmed=True, deleteKey=True)
        self.assertIn("new-test", self.env.read_text())
        self.assertIn("sample", load_json(self.file)["profiles"])

    def test_profile_management_does_not_bypass_history_policy(self):
        self.start(options=Options(history_policy="deny"))
        self.agent.query("An earlier message")
        self.run_op(
            "connections",
            "save",
            name="office",
            auth="none",
            create=True,
            backend="openai",
            model="example",
            baseUrl="https://example.invalid/v1",
        )
        self.control.action("/api/model", {"profile": "office"})
        self.control.thread.join(3)
        self.assertEqual(self.agent.engine.route.backend, "demo")
        self.assertIn("History transfer", dumps(self.control.since(0)))

    def test_copy_can_share_only_a_matching_endpoint_and_rotates_independently(self):
        self.start()
        old = self.run_op("connections", "save", **CUSTOM)
        clone = dict(
            CUSTOM,
            name="second",
            model="different",
            auth="source",
            apiKey="",
            sourceProfile="sample",
        )
        for change in (
            {"baseUrl": "https://other.invalid"},
            {"backend": "anthropic"},
            {"accountId": "other"},
        ):
            with self.subTest(change=change), self.assertRaisesRegex(KisoError, "共有"):
                self.run_op("connections", "probe", **{**clone, **change})
        saved = self.run_op("connections", "save", **clone)
        self.assertEqual(old["keyEnv"], saved["keyEnv"])
        self.assertFalse(self.row("connections", "second")["removableKey"])
        self.run_op("connections", "save", **dict(CUSTOM, create=False, apiKey="rotated"))
        self.assertEqual(self.cfg.route(backend="sample").key, "rotated")
        self.assertEqual(self.cfg.route(backend="second").key, CUSTOM["apiKey"])
        self.assertTrue(self.row("connections", "second")["removableKey"])

    def test_editor_refuses_out_of_date_revision_and_concurrent_turns(self):
        self.start()
        old = self.view("skills")["revision"]
        self.run_op("tools", "set", changes={"Read": "ask"})
        with self.assertRaisesRegex(KisoError, "更新"):
            self.run_op("skills", "save", revision=old, **SKILL)
        old = self.view("tools")["revision"]
        save_json(self.file, {"external": True})
        with self.assertRaisesRegex(KisoError, "更新"):
            self.run_op("tools", "set", changes={"Bash": "deny"}, revision=old)
        self.assertEqual(load_json(self.file), {"external": True})
        for attr in ("busy", "listing", "scanning", "managing"):
            setattr(self.control, attr, True)
            try:
                with self.assertRaises(KisoError):
                    self.view("connections")
            finally:
                setattr(self.control, attr, False)
        old = self.control.state()["destination"]
        self.agent.switch_model(backend="demo")
        with self.assertRaisesRegex(KisoError, "送信先"):
            self.control.action("/api/query", {"destination": old, "prompt": "hello"})

    def test_transaction_rolls_back_on_hook_veto_and_io_error(self):
        self.env.write_text("# leave this alone\n")
        self.start({"extra": "before"})
        before = self.file.read_bytes()
        with patch.object(self.agent.hooks, "fire", return_value=HookResult(decision="deny")):
            with self.assertRaisesRegex(KisoError, "ConfigChange"):
                self.run_op("connections", "save", **CUSTOM)
            with self.assertRaises(KisoError):
                self.run_op("skills", "save", **SKILL)
        self.assertNotIn("meeting", self.agent.extensions.skills)
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(self.env.read_text(), "# leave this alone\n")
        from kiso.panel_settings import _write

        def disk(path, value):
            if path == self.file:
                raise OSError("full")
            _write(path, value)

        with patch("kiso.panel_settings._write", side_effect=disk), self.assertRaises(KisoError):
            self.run_op("connections", "save", **CUSTOM)
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(self.env.read_text(), "# leave this alone\n")
        self.assertNotIn("sample", self.control.choices)

    def test_no_following_links_or_multiline_overwrite(self):
        source = 'export KEY="old"\r\nFOO="a\nKEY=not-a-binding\nb"\n# note\n'
        new = rewrite(source, "KEY", "a'bc\\#")
        self.assertIn("KEY=not-a-binding", new)
        self.assertEqual(EnvFile(self.env, new, explicit=True).get("KEY"), "a'bc\\#")
        for raw in ("KEY=1\nKEY=2", "KEY='abc\nx'", "OPEN='no"):
            with self.assertRaises(KisoError):
                rewrite(raw, "KEY", "new")
        if os.name == "nt":
            return
        self.start()
        target = self.root / "file"
        target.write_text("before")
        self.env.symlink_to(target)
        with self.assertRaises(KisoError):
            self.run_op("connections", "save", **CUSTOM)
        (self.home / "skills").symlink_to(self.root)
        with self.assertRaises(KisoError):
            self.run_op("skills", "save", **SKILL)
        self.assertFalse((self.root / "meeting").exists())
        self.file.symlink_to(target)
        with self.assertRaises(KisoError):
            self.view("tools")
        self.assertEqual(target.read_text(), "before")


class TestExtensionSettings(PanelFixture):
    def test_japanese_skill_and_tool_gate(self):
        self.start()
        self.run_op(
            "skills", "save", **dict(SKILL, name="週報作成", source="description\n$ARGUMENTS\n")
        )
        self.assertIn("月曜日", self.agent.invoke_skill("週報作成", "月曜日", manual=True))
        self.assertTrue(self.row("skills", "週報作成")["manual"])
        self.run_op("tools", "set", changes={"Skill": "deny"})
        self.assertFalse(self.row("skills", "週報作成")["manual"])
        self.assertFalse(self.control.state()["work_skills"])
        self.assertNotIn(
            "週報作成", self.control.action("/api/complete", {"prefix": "/"})["commands"]
        )

    def test_update_requires_confirmation_and_disabled_install_starts_nothing(self):
        self.start()

        def inspect(version):
            content = archive({"wrapped/plugin.json": dumps({"name": "suite", "version": version})})
            return self.run_op("plugins", "inspect", archive=content)

        old = inspect("v1")
        with patch.object(self.agent, "reload_plugins") as reload:
            self.run_op("plugins", "install", enabled=False, confirmed=True, preview=old["preview"])
            reload.assert_not_called()
        item = self.view("plugins")["items"][0]
        self.run_op("plugins", "toggle", enabled=True, confirmed=True, id=item["id"])
        new = inspect("v2")
        self.assertEqual(new["replaces"], old["source"])
        self.run_op(
            "plugins", "install", enabled=True, confirmed=True, replace=True, preview=new["preview"]
        )
        self.assertEqual(self.agent.extensions.plugins["suite"]["version"], "v2")
        self.assertFalse(Path(old["source"]).exists())
        self.assertTrue(Path(new["source"]).is_file())
        self.start()
        self.assertEqual(self.agent.extensions.plugins["suite"]["version"], "v2")

    def test_disabled_plugin_preview_update_and_tamper_detection(self):
        self.start()

        def inspect(version):
            return self.run_op(
                "plugins",
                "inspect",
                archive=archive(
                    {
                        "plugin.json": dumps({"name": "mail", "version": version}),
                        "skills/message/SKILL.md": "Draft a reply",
                    }
                ),
            )

        with patch.object(self.agent, "reload_plugins") as reload:
            original = inspect("1")
            self.run_op(
                "plugins", "install", enabled=False, confirmed=True, preview=original["preview"]
            )
            update = inspect("2")
            self.assertEqual(update["replaces"], original["source"])
            self.assertFalse(update["wasEnabled"])
            self.run_op(
                "plugins",
                "install",
                enabled=False,
                confirmed=True,
                replace=True,
                preview=update["preview"],
            )
            self.assertFalse(Path(original["source"]).exists())
            (row,) = self.view("plugins")["items"]
            self.assertEqual(row["title"], "mail")
            self.assertFalse(row["enabled"])
            report = self.run_op("plugins", "detail", id=row["id"])
            self.assertEqual(report["entries"][0]["skills"], ["mail:message"])
            self.assertEqual(report["entries"][0]["version"], "2")
            self.assertEqual(report["sha256"], update["sha256"])
            self.assertNotIn("mail:message", self.agent.extensions.skills)
            Path(update["source"]).write_bytes(b"changed")
            with self.assertRaisesRegex(KisoError, "ZIP"):
                self.run_op("plugins", "toggle", enabled=True, confirmed=True, id=row["id"])
            self.run_op("plugins", "delete", confirmed=True, id=row["id"])
            self.assertTrue(Path(update["source"]).exists())
            reload.assert_not_called()

    def test_user_skill_lifecycle_and_stale_file_protection(self):
        self.start()
        self.run_op("skills", "save", **SKILL)
        self.assertTrue(self.row("skills", "meeting")["editable"])
        self.assertIn("meeting", self.agent.extensions.available())
        self.assertIn("meeting", self.control.action("/api/complete", {"prefix": "/"})["commands"])
        doc = self.run_op("skills", "detail", name="meeting")
        self.assertEqual(doc["source"], SKILL["source"])
        path = Path(doc["location"])
        change = dict(SKILL, create=False, source="再編集", version=doc["version"])
        self.run_op("skills", "save", **change)
        self.assertEqual(self.agent.extensions.skills["meeting"].body, "再編集")
        path.write_text("outside")
        with self.assertRaisesRegex(KisoError, "更新"):
            self.run_op("skills", "save", **change)
        self.assertEqual(path.read_text(), "outside")
        self.run_op("skills", "reload")
        self.assertEqual(self.agent.extensions.skills["meeting"].body, "outside")
        self.run_op(
            "skills",
            "delete",
            name="meeting",
            confirmed=True,
            version=self.run_op("skills", "detail", name="meeting")["version"],
        )
        self.assertFalse(path.exists())
        self.assertNotIn("meeting", self.agent.extensions.skills)

    def test_disabled_work_skill_disappears_from_shortcuts_and_runtime(self):
        self.start()
        self.run_op("skills", "toggle", name="minutes", enabled=False)
        self.assertFalse(self.row("skills", "minutes")["enabled"])
        self.assertNotIn("minutes", [v["name"] for v in self.control.state()["work_skills"]])
        self.assertNotIn("minutes", self.agent.extensions.available(manual=True))
        with self.assertRaises(KisoError):
            self.agent.invoke_skill("minutes", manual=True)
        self.start()
        self.assertFalse(self.row("skills", "minutes")["enabled"])
        self.run_op("skills", "toggle", name="minutes", enabled=True)
        self.assertIn("minutes", self.agent.extensions.available(manual=True))
        self.assertIn("minutes", [v["name"] for v in self.control.state()["work_skills"]])

    def test_no_shadow_or_edit_bundled_or_project_skill(self):
        folder = self.root / ".kiso" / "skills" / "custom"
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text("Project")
        self.start()
        for name in ("minutes", "custom", "help", "../escape", "bad/name", "file..dot"):
            with self.subTest(name=name), self.assertRaises(KisoError):
                self.run_op("skills", "save", **dict(SKILL, name=name))
        for name in ("minutes", "custom"):
            with self.assertRaises(KisoError):
                self.run_op("skills", "delete", name=name, confirmed=True)
        for source in ("", "---\nname: other\n---\nx", "---\nhooks: x\n---\nx", "a" * 256001):
            with self.assertRaises(KisoError):
                self.run_op("skills", "save", **dict(SKILL, source=source))
        with self.assertRaises(KisoError):
            self.run_op("skills", "save", **dict(SKILL, confirmed=False))

    def test_exact_tool_modes_cannot_relax_other_denials(self):
        self.start({"permissions": {"allow": ["Read"], "deny": ["Bash", "Read(./private)"]}})
        self.run_op("tools", "set", changes={"Read": "ask", "Bash": "ask", "Write": "deny"})
        a = self.agent
        decision = a.runner.decide("Read", {"file_path": "other"})
        self.assertTrue(decision.locked)
        self.assertEqual(decision.action, "ask")
        self.assertEqual(a.runner.decide("Read", {"file_path": "private"}).action, "deny")
        self.assertFalse(a.policy.visible("Bash"))
        self.assertNotIn("Write", a.runner.available())
        self.assertTrue(a.policy.visible("Edit"))
        self.assertFalse(a.policy.child().visible("Write"))
        with self.assertRaises(KisoError):
            self.run_op("tools", "set", changes={"Read": "allow"})
        self.start()
        self.assertNotIn("Write", self.agent.runner.available())
        self.run_op(
            "tools", "set", changes={"Read": "default", "Bash": "default", "Write": "default"}
        )
        self.assertFalse(self.agent.policy.visible("Bash"))
        self.assertIn("Write", self.agent.runner.available())
        self.assertNotIn("Read", self.agent.policy.tool_modes)
        self.assertEqual(load_json(self.file)["permissions"]["deny"][0], "Bash")

    def test_safe_bare_restricted_and_source_options(self):
        for kw in ({"safe": True}, {"bare": True}, {"restricted": True}, {"sources": "local"}):
            self.start(**kw)
            for section in ("connections", "skills", "tools", "mcp", "plugins"):
                with self.subTest(section=section, kw=kw):
                    self.assertFalse(self.view(section)["writable"])
                    with self.assertRaises(KisoError):
                        self.run_op(section, "save", **SKILL)
        self.start(options=Options(strict_mcp=True))
        self.assertFalse(self.view("mcp")["writable"])
        with self.assertRaises(KisoError):
            self.run_op(
                "mcp",
                "save",
                name="new",
                type="stdio",
                **SERVER,
                create=True,
                enabled=True,
                confirmed=True,
            )

    def test_install_preview_is_inert_and_managed_zip_reversible(self):
        self.start()
        content = archive(
            {
                "suite/plugin.json": dumps(
                    {"name": "office", "version": "1.2", "hooks": {"SessionStart": []}}
                ),
                "suite/skills/mail/SKILL.md": "Draft the message",
                "suite/.mcp.json": dumps({"mcpServers": {"local": {**SERVER, "disabled": True}}}),
            }
        )
        preview = self.run_op("plugins", "inspect", archive=content)
        self.assertEqual(preview["hooks"], ["SessionStart"])
        self.assertIn("office:mail", preview["entries"][0]["skills"])
        path = Path(preview["source"])
        self.assertFalse(path.exists())
        self.assertFalse(self.agent.extensions.plugins)
        self.assertNotIn("office_local", self.agent.mcp.servers)
        args = {"enabled": True, "preview": preview["preview"]}
        with self.assertRaises(KisoError):
            self.run_op("plugins", "install", **args)
        self.run_op("plugins", "install", confirmed=True, **args)
        self.assertTrue(path.is_file())
        self.assertIn("office:mail", self.agent.extensions.skills)
        self.assertIn("office_local", self.agent.mcp.servers)
        self.assertIn("SessionStart", self.agent.hooks.base)

        def use(op, **params):
            row = self.view("plugins")["items"][0]
            self.run_op("plugins", op, id=row["id"], confirmed=True, **params)

        use("toggle", enabled=False)
        self.assertNotIn("office:mail", self.agent.extensions.skills)
        self.assertNotIn("office_local", self.agent.mcp.servers)
        self.start()
        self.assertFalse(self.view("plugins")["items"][0]["enabled"])
        use("toggle", enabled=True)
        self.assertIn("office:mail", self.agent.extensions.skills)
        use("delete")
        self.assertFalse(path.exists())
        self.assertFalse(self.agent.extensions.plugins)

    def test_marketplace_and_local_folder_rechecked(self):
        self.start()
        source = self.root / "extensions"
        path = source / "office"
        path.mkdir(parents=True)
        save_json(path / "plugin.json", {"name": "office"})
        (source / "marketplace.json").write_text(
            dumps({"name": "team", "plugins": [{"name": "office", "source": "office"}]})
        )
        self.run_op("plugins", "addMarket", confirmed=True, source=str(source))
        catalog = self.run_op("plugins", "catalog")
        self.assertEqual(catalog["markets"][0]["plugins"][0]["name"], "office@team")
        preview = self.run_op("plugins", "inspect", source="office@team")
        save_json(path / "plugin.json", {"name": "changed"})
        with self.assertRaisesRegex(KisoError, "内容が変わり"):
            self.run_op(
                "plugins", "install", confirmed=True, preview=preview["preview"], enabled=True
            )
        preview = self.run_op("plugins", "inspect", source=str(path))
        self.run_op("plugins", "install", confirmed=True, preview=preview["preview"], enabled=True)
        row = self.view("plugins")["items"][0]
        self.run_op("plugins", "delete", id=row["id"], confirmed=True)
        self.assertTrue((path / "plugin.json").exists())
        self.run_op("plugins", "removeMarket", name="team", confirmed=True)
        self.assertFalse(self.run_op("plugins", "catalog")["markets"])

    def test_plugin_rejects_bad_archives_duplicate_names_and_no_residue(self):
        self.start()
        for raw in (
            "!!!",
            archive({"../bad": "bad"}),
            archive({"plugin.json": '{"name":"../bad"}'}),
        ):
            with self.assertRaises(KisoError):
                self.run_op("plugins", "inspect", archive=raw)
        for i in range(2):
            preview = self.run_op(
                "plugins",
                "inspect",
                archive=archive({"plugin.json": dumps({"name": "same", "version": str(i)})}),
            )
            kwargs = {"preview": preview["preview"], "enabled": True, "confirmed": True}
            if i == 0:
                self.run_op("plugins", "install", **kwargs)
            else:
                with self.assertRaises(KisoError):
                    self.run_op("plugins", "install", **kwargs)
                self.assertFalse(Path(preview["source"]).exists())
        self.assertEqual(len(load_json(self.file)["plugins"]), 1)
        self.assertEqual(list(self.agent.extensions.plugins), ["same"])


class TestMcpSettings(PanelFixture):
    def server(self):
        try:
            remote = ThreadingHTTPServer(("127.0.0.1", 0), Endpoint)
        except PermissionError:
            self.skipTest("Loopback disabled")
        remote.sim = Protocol(f"http://127.0.0.1:{remote.server_port}")
        thread = threading.Thread(
            target=remote.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        thread.start()
        self.addCleanup(remote.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(remote.shutdown)
        return remote.sim

    def mcp(self, op, **kw):
        return self.run_op("mcp", op, **{"name": "docs", "confirmed": True, **kw})

    def test_stdio_and_per_server_tools(self):
        self.start()
        args = {**SERVER, "type": "stdio", "create": True, "enabled": True}
        with self.assertRaises(KisoError):
            self.mcp("save", **args, confirmed=False)
        self.assertFalse(self.agent.mcp.clients)
        self.assertEqual(self.mcp("save", **args)["status"], "connected")
        tool = "mcp__docs__echo"
        self.assertIn(tool, self.row("mcp", "docs")["tools"])
        self.assertIn(tool, self.agent.runner.available())
        self.run_op("tools", "set", changes={tool: "deny"})
        self.assertNotIn(tool, self.agent.runner.available())
        self.mcp("disconnect")
        self.assertNotIn("docs", self.agent.mcp.clients)
        self.mcp("reconnect")
        self.assertEqual(self.row("mcp", "docs")["status"], "connected")
        self.mcp("toggle", enabled=False)
        self.assertFalse(self.agent.mcp.tools)
        self.start()
        self.assertFalse(self.agent.mcp.clients)
        self.assertEqual(self.row("mcp", "docs")["status"], "disabled")
        self.mcp("toggle", enabled=True)
        self.assertNotIn(tool, self.agent.runner.available())
        self.mcp("save", **dict(args, create=False, timeout=4))
        self.assertEqual(load_json(self.file)["mcpServers"]["docs"]["timeout"], 4)
        self.mcp("delete")
        self.assertFalse(self.agent.mcp.servers)
        self.assertNotIn("docs", load_json(self.file)["mcpServers"])

    def test_unavailable_server_can_be_repaired_and_secrets_are_hidden(self):
        self.start(
            {
                "mcpServers": {
                    "private": {
                        "type": "http",
                        "url": "https://example.invalid/mcp",
                        "headers": {"Authorization": "Bearer old-value"},
                        "disabled": True,
                    },
                    "other": {
                        "command": "run",
                        "args": ["--token", "other-value"],
                        "env": {"VAR": "secret-value"},
                        "disabled": True,
                    },
                }
            }
        )
        data = dumps(self.view("mcp"))
        for value in ("old-value", "other-value", "secret-value"):
            self.assertNotIn(value, data)
        result = self.mcp(
            "save",
            command=str(self.root / "does-not-exist"),
            type="stdio",
            create=True,
            enabled=True,
        )
        self.assertEqual(result["status"], "error")
        self.assertTrue(self.row("mcp", "docs")["editable"])
        self.mcp("save", **SERVER, type="stdio", enabled=True)
        self.assertIn("docs", self.agent.mcp.clients)
        self.mcp("delete")
        with self.assertRaises(KisoError):
            self.mcp(
                "save",
                type="http",
                url="https://example.invalid/",
                enabled=False,
                create=True,
                refs={"Authorization": "Bearer abc"},
            )

    def test_bearer_from_env_cannot_move_to_project_url(self):
        sim = self.server()
        self.start()
        value = "test-text-no-store"
        sim.valid = value
        data = self.mcp(
            "save",
            type="http",
            auth="token",
            token=value,
            url=sim.resource,
            create=True,
            enabled=True,
        )
        self.assertEqual(data["status"], "connected")
        self.assertNotIn(value, self.file.read_text())
        self.assertNotIn(value, dumps(self.view("mcp")))
        self.assertIn(value, self.env.read_text())
        with self.assertRaisesRegex(KisoError, "引き継げ"):
            self.mcp("save", type="sse", auth="keep", url=sim.resource + "/new", enabled=False)
        save_json(self.root / ".mcp.json", {"mcpServers": {"docs": {"url": sim.resource + "/new"}}})
        c = Config.load(self.root, home=self.home, trust=True)
        other = MCP(c, configs(c))
        with self.assertRaisesRegex(KisoError, "do not match"):
            other.connect("docs")
        self.mcp("delete", deleteKey=True)
        self.assertNotIn(value, self.env.read_text())

    def test_oauth_in_panel_with_explicit_approval_and_logout(self):
        sim = self.server()
        self.start()
        self.mcp("save", type="http", url=sim.resource, create=True, enabled=True)
        self.assertEqual(self.row("mcp", "docs")["status"], "needs-auth")
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(self.mcp, "login")
            try:
                end = time.monotonic() + 5
                while not (link := self.control.action("/api/oauth", {})["link"]):
                    self.assertLess(time.monotonic(), end)
                    time.sleep(0.01)
                self.assertNotIn(link, dumps(self.control.state()))
                with urllib.request.urlopen(sim.callback(link), timeout=5) as response:
                    self.assertEqual(response.status, 200)
                self.assertEqual(pending.result(5)["status"], "connected")
            finally:
                self.control.action("/api/oauth", {"cancel": True})
        self.assertNotIn(sim.valid, dumps(self.view("mcp")))
        self.assertFalse(self.control.action("/api/oauth", {})["link"])
        self.assertEqual(self.mcp("logout")["revocation"], "requested")
        self.assertNotIn("docs", self.agent.mcp.clients)
