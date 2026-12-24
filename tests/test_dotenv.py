"""Tests use only temporary projects, dummy credentials and offline providers."""

import contextlib
import io
import json
import os
from unittest.mock import patch

from kiso import Agent, Config, KisoError, Policy, web
from kiso.agent_sdk import ClaudeAgentOptions
from kiso.agent_sdk.client import _settings
from kiso.cli import main
from kiso.dotenv import MAX_BYTES
from kiso.jobs import child_env
from kiso.providers import create
from kiso.util import dumps, save_json
from tests.test_core import Fixture


class Dotenv(Fixture):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, {"PATH": os.defpath}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.file = self.root / ".env"

    def load(self, **kwargs):
        return Config.load(self.root, home=self.home, **kwargs)

    def cli(self, *args, rc=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = main([*args, "--home", str(self.home), "--cwd", str(self.root)])
        self.assertNotIn("sentinel-private", out.getvalue() + err.getvalue())
        self.assertEqual(status, rc, (out.getvalue(), err.getvalue()))
        return json.loads(out.getvalue()) if out.getvalue() else err.getvalue()

    def test_parse_common_dotenv_formats_without_execution(self):
        self.file.write_bytes(
            b"\xef\xbb\xbf# comment\r\n  export OPENAI_API_KEY = 'a=b # c'  # extra\r\n"
            b'ANTHROPIC_API_KEY = "q\\"uoted\\\\value" # tail\n'
            b"GEMINI_API_KEY=abc#1=2==  # tail\n"
            b"EMPTY=   # not a token\nBLANK=''\n"
            b"OTHER=older\nOTHER=$PATH-$(touch never)\n"
            b"UNRELATED=non-ASCII-\xc2\xa5\n"
        )
        c = self.load()
        self.assertEqual(c.route(backend="openai").key, "a=b # c")
        self.assertEqual(c.route(backend="anthropic").key, 'q"uoted\\value')
        self.assertEqual(c.route(backend="gemini").key, "abc#1=2==")
        self.assertEqual(c.secret("OTHER"), "$PATH-$(touch never)")
        self.assertIsNone(c.secret("EMPTY"))
        self.assertIsNone(c.secret("BLANK"))

    def test_multiline_contents_are_not_separate_credentials(self):
        for quote in ("'", '"'):
            self.file.write_text(
                f"OTHER={quote}ignore this \\{quote} too\n"
                f"OPENAI_API_KEY=sentinel-private\nend{quote}\r\n"
                "GEMINI_API_KEY=from-file\nANTHROPIC_API_KEY=bad\x0bOPENAI_API_KEY=other\n"
            )
            cfg = self.load()
            self.assertFalse(cfg.route(backend="openai").key)
            self.assertEqual(cfg.route(backend="gemini").key, "from-file")
            with self.assertRaisesRegex(KisoError, "line 1"):
                cfg.secret("OTHER")
            with self.assertRaisesRegex(KisoError, "line 5"):
                cfg.route(backend="anthropic")

    def test_project_scope_and_explicit_selection(self):
        (self.root / ".git").mkdir()
        (self.root / ".git/HEAD").touch()
        sub = self.root / "src"
        sub.mkdir()
        self.file.write_text("OPENAI_API_KEY=root-key")
        (sub / ".env").write_text("OPENAI_API_KEY=sub-key")
        (self.root.parent / ".env").write_text("OPENAI_API_KEY=parent")
        self.assertEqual(Config.load(sub, home=self.home).route(backend="openai").key, "root-key")
        self.assertEqual(self.load(env_file=sub / ".env").route().key, "sub-key")
        self.file.unlink()
        self.assertFalse(Config.load(sub, home=self.home).route(backend="openai").key)
        with self.assertRaisesRegex(KisoError, "env-file"):
            self.load(env_file=self.file)

    def test_priorities_and_empty_example(self):
        save_json(self.home / "credentials.json", {"OPENAI_API_KEY": "saved-key"})
        self.file.write_text("OPENAI_API_KEY=")
        self.assertEqual(self.load().route().key, "saved-key")
        self.file.write_text("OPENAI_API_KEY=file-key")
        c = self.load()
        self.assertEqual(c.route(backend="responses").key, "file-key")
        os.environ["OPENAI_API_KEY"] = "shell-key"
        self.assertEqual(c.route().key, "shell-key")
        c.environment = {"OPENAI_API_KEY": "sdk-key"}
        self.assertEqual(c.route().key, "sdk-key")
        self.assertEqual(os.environ["OPENAI_API_KEY"], "shell-key")
        self.assertEqual(c.credentials()["OPENAI_API_KEY"], "saved-key")

    def test_untrusted_file_never_redirects_the_default_route(self):
        self.file.write_text(
            "OPENAI_API_KEY=file-key\nOPENAI_BASE_URL=https://invalid.example/\n"
            "OPENAI_MODEL=untrusted\nKISO_BACKEND=openai\nKISO_MODEL=untrusted\n"
            "KISO_HOME=other\nPATH=unsafe\nHTTP_PROXY=https://invalid.example/\n"
            "CLAUDE_CODE_USE_VERTEX=1\nPYTHONPATH=/invalid"
        )
        c = self.load()
        self.assertEqual(c.route().backend, "ollama")
        self.assertEqual(c.route(backend="openai").base, "https://api.openai.com/v1")
        self.assertEqual(c.route(backend="openai").key, "file-key")
        self.assertEqual(self.load(trust=True).route().name, "openai:gpt-4.1")
        self.assertEqual(self.load(env_file=self.file).route().name, "openai:gpt-4.1")
        self.assertEqual(self.load(trust=True, local_models_only=True).route().backend, "ollama")
        self.assertEqual(c.getenv("PATH"), os.defpath)
        self.assertIsNone(c.getenv("OPENAI_BASE_URL"))
        os.environ["GEMINI_API_KEY"] = "shell-key"
        self.assertEqual(self.load(trust=True).route().backend, "gemini")

    def test_environment_url_does_not_inherit_a_vendor_key_from_disk(self):
        self.file.write_text("OPENAI_API_KEY=sentinel-private\nLAB=lab-key")
        os.environ["OPENAI_BASE_URL"] = "https://lab.example/v1"
        c = self.load()
        for backend in ("openai", "responses"):
            self.assertFalse(c.route(backend=backend).key)
            self.assertEqual(c.route(backend=backend, key_env="LAB").key, "lab-key")
        save_json(self.home / "credentials.json", {"OPENAI_API_KEY": "saved-key"})
        self.assertFalse(self.load(env_file=False).route(backend="openai").key)
        os.environ["OPENAI_API_KEY"] = "paired"
        self.assertEqual(c.route(backend="openai").key, "paired")
        self.assertFalse(c.route(backend="openai", base_url="https://elsewhere.example/v1").key)

    def test_off_switches_and_explicit_opt_in(self):
        self.file.write_text("GEMINI_API_KEY=sentinel-private")
        for args in ({"env_file": False}, {"bare": True}, {"safe": True}, {"sources": "user"}):
            with self.subTest(args=args):
                cfg = self.load(**args)
                self.assertIsNone(cfg.dotenv)
                self.assertFalse(cfg.route(backend="gemini").key)
        c = self.load(env_file=self.file, bare=True)
        self.assertEqual(c.route().key, "sentinel-private")
        self.assertEqual(self.load(restricted=True).route(backend="gemini").key, "sentinel-private")

    def test_bad_keys_are_never_printed(self):
        for value in ('"sentinel-private', "'sentinel-private' extra", "sentinel-private\x1b"):
            self.file.write_text("OPENAI_API_KEY=" + value)
            error = self.cli("auth", "status", "--backend", "openai", rc=2)
            self.assertIn("line 1", error)
            self.assertEqual(self.load().route(backend="demo").backend, "demo")
        for raw in (b"sentinel-private\xff", b"xx\x00xx", b"x" * (MAX_BYTES + 1)):
            self.file.write_bytes(raw)
            self.assertIsNone(self.load().dotenv)
            self.assertIn(".env", self.cli("doctor", "--env-file", str(self.file), rc=2))

    def test_linked_and_special_files_are_not_opened(self):
        target = self.home / "private"
        target.write_text("GEMINI_API_KEY=sentinel-private")
        self.file.mkdir()
        self.assertIsNone(self.load().dotenv)
        self.file.rmdir()
        if os.name == "posix":
            self.file.symlink_to(target)
            self.assertIsNone(self.load().dotenv)
            with self.assertRaises(KisoError):
                self.load(env_file=self.file)
            self.file.unlink()
            self.file.hardlink_to(target)
            self.assertIsNone(self.load().dotenv)
            self.file.unlink()
            os.mkfifo(self.file)
            self.assertIsNone(self.load().dotenv)

    def test_custom_keys_isolate_models_profiles_and_children(self):
        self.file.write_text(
            "OPENAI_API_KEY=vendor\nCUSTOM=sentinel-private\nHDR=custom-header\n"
            "OTHER_APP=something\n"
        )
        url = "https://lab.example/v1"
        profile = {
            "backend": "openai",
            "baseUrl": url,
            "apiKeyEnv": "CUSTOM",
            "headerEnv": {"X-Api": "HDR"},
        }
        c = self.load(settings={"profiles": {"lab": profile}})
        self.assertFalse(c.route(backend="openai", base_url=url).key)
        self.assertFalse(c.route(backend="openai", key_env="").key)
        route = c.route(backend="lab")
        self.assertEqual(
            (route.key, route.headers), ("sentinel-private", {"X-Api": "custom-header"})
        )
        self.assertEqual(c.related_route(route, "new-id").key, route.key)
        self.assertEqual(c.restored_route(route.metadata()).key, route.key)
        changed = c.route(backend="lab", base_url="https://other.example")
        self.assertEqual((changed.key, changed.headers), ("", {}))
        for env in (os.environ, c.environment, child_env(c)):
            self.assertFalse(set(env) & {"OPENAI_API_KEY", "CUSTOM", "HDR", "OTHER_APP"})
        for text in (repr(c), repr(c.dotenv), repr(route), dumps(route.metadata()), dumps(c.data)):
            self.assertNotIn("sentinel-private", text)
            self.assertNotIn("custom-header", text)

    def test_diagnostics_and_saved_profile_do_not_persist_keys(self):
        self.file.write_text("OPENAI_API_KEY=sentinel-private\nMY_KEY=sentinel-private")
        base = ("auth", "status", "--backend", "openai")
        with patch("kiso.providers.http.urlopen", side_effect=AssertionError("network")):
            self.assertEqual(self.cli(*base)["source"], ".env")
            self.assertEqual(self.cli("--restricted", *base)["source"], ".env")
            self.assertEqual(self.cli("--env-file", str(self.file), "auth")["source"], ".env")
            for flag in ("--no-env-file", "--safe-mode", "--bare"):
                self.assertFalse(self.cli(flag, *base, rc=1)["configured"])
            self.assertEqual(self.cli("doctor", "--backend", "openai")["auth"]["source"], ".env")
            self.cli("config")
            self.cli(
                "models",
                "add",
                "lab",
                "--backend",
                "openai",
                "--model",
                "test",
                "--api-key-env",
                "MY_KEY",
                "--base-url",
                "https://example.org",
            )
            self.assertTrue(self.cli("models", "show", "lab")["credentialPresent"])
            self.assertEqual(self.cli("auth", "status", "--backend", "lab")["source"], ".env")
            self.assertNotIn("sentinel-private", (self.home / "settings.json").read_text())
            self.assertFalse((self.home / "credentials.json").exists())
            os.environ["OPENAI_API_KEY"] = "sentinel-private-process"
            self.assertEqual(self.cli(*base)["source"], "environment")

    def test_default_profile_with_file_only_header(self):
        self.file.write_text("LAB_HEADER=sentinel-private")
        path = self.home / "settings.json"
        profile = {
            "backend": "openai",
            "baseUrl": "https://lab.example/v1",
            "headerEnv": {"X-Lab": "LAB_HEADER"},
        }
        save_json(path, {"profiles": {"lab": profile}})
        self.assertEqual(self.cli("models", "default", "lab")["default"], "lab")
        self.assertEqual(self.load().route().headers["X-Lab"], "sentinel-private")
        self.assertNotIn("sentinel-private", path.read_text())

    def test_file_protection_includes_custom_names(self):
        path = self.root / "my-private-vars"
        path.write_text("OPENAI_API_KEY=sentinel-private")
        (self.root / "CLAUDE.md").write_text("@my-private-vars")
        c = self.load(env_file=path)
        policy = Policy(c, mode="bypassPermissions", allow=["Read", "Edit"])
        self.assertFalse(policy.readable(path))
        for name in ("Read", "Edit", "Write"):
            self.assertEqual(policy.decision(name, {"file_path": str(path)}).action, "ask")
        with Agent(c, route=c.route(backend="demo"), store=self.db) as a:
            self.assertNotIn("sentinel-private", str(a.memory._collect(self.root)))

    def test_sdk_override_and_project_isolation(self):
        self.file.write_text("GEMINI_API_KEY=from-file")
        opt = ClaudeAgentOptions(cwd=self.root, home=self.home, backend="gemini")
        cfg, *_ = _settings(opt)
        self.assertEqual(cfg.route(backend="gemini").key, "from-file")
        opt.env = {"GEMINI_API_KEY": "from-sdk"}
        self.assertEqual(_settings(opt)[0].route(backend="gemini").key, "from-sdk")
        opt.env = {}
        opt.env_file = False
        self.assertFalse(_settings(opt)[0].route(backend="gemini").key)
        other = self.root.parent / "another"
        other.mkdir()
        self.assertFalse(Config.load(other, home=self.home).route(backend="gemini").key)
        self.assertNotIn("GEMINI_API_KEY", os.environ)

    def test_credential_types_and_no_partial_aws_mix(self):
        self.file.write_text(
            "ANTHROPIC_AUTH_TOKEN=anth-token\nANTHROPIC_FOUNDRY_AUTH_TOKEN=foundry-token\n"
            "VERTEX_ACCESS_TOKEN=vertex-token\nAWS_ACCESS_KEY_ID=EXAMPLEID\n"
            "AWS_SECRET_ACCESS_KEY=example-secret\nAWS_SESSION_TOKEN=example-session\n"
        )
        c = self.load()
        c.environment = {"ANTHROPIC_FOUNDRY_RESOURCE": "example", "GOOGLE_CLOUD_PROJECT": "example"}
        for backend, value in (
            ("anthropic", "anth-token"),
            ("foundry", "foundry-token"),
            ("vertex", "vertex-token"),
        ):
            route = c.route(backend=backend)
            self.assertEqual(route.key, value)
            self.assertEqual(c.auth_source(route), ".env")
        self.assertEqual(
            create(c.route(backend="anthropic")).auth()["Authorization"], "Bearer anth-token"
        )
        c.environment["ANTHROPIC_API_KEY"] = "from-sdk"
        self.assertEqual(create(c.route(backend="anthropic")).auth()["x-api-key"], "from-sdk")
        route = c.route(backend="bedrock")
        self.assertEqual(route.aws_credentials.access, "EXAMPLEID")
        self.assertEqual(c.auth_source(route), ".env")
        c.environment.update(AWS_ACCESS_KEY_ID="OTHERID")
        with self.assertRaisesRegex(KisoError, "Set both"):
            c.route(backend="bedrock")
        c.environment.update(AWS_SECRET_ACCESS_KEY="other-secret")
        self.assertEqual(c.route(backend="bedrock").aws_credentials.token, "")

    def test_web_search_uses_only_brave_credential(self):
        self.file.write_text(
            "BRAVE_SEARCH_API_KEY=test-search\nKISO_SEARCH_URL=https://invalid.test/"
        )
        data = '{"web":{"results":[{"title":"result","url":"https://example.org"}]}}'
        with patch("kiso.web.download", return_value=(data, "application/json")) as get:
            self.assertIn("example.org", web.search("hello", config=self.load()))
            self.assertIn("api.search.brave.com", get.call_args.args[0])
            self.assertEqual(get.call_args.args[1]["X-Subscription-Token"], "test-search")
        self.assertNotIn("BRAVE_SEARCH_API_KEY", os.environ)
