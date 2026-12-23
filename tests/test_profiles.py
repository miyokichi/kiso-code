import contextlib
import io
import json
import os
from unittest.mock import patch

from kiso import Config
from kiso.cli import main, make_route, parser
from kiso.providers import create
from kiso.types import Request
from kiso.util import load_json, save_json

from .test_core import Fixture


class Profiles(Fixture):
    def setUp(self):
        super().setUp()
        self.settings = self.home / "settings.json"
        env = patch.dict(
            os.environ, {"PATH": os.defpath, "LAB_CREDENTIAL": "not-in-the-file"}, clear=True
        )
        env.start()
        self.addCleanup(env.stop)

    def command(self, *args, error=False):
        capture, err = io.StringIO(), io.StringIO()
        cli = [
            "models",
            "--cwd",
            str(self.root),
            "--home",
            str(self.home),
            "--output-format",
            "json",
            *args,
        ]
        with contextlib.redirect_stdout(capture), contextlib.redirect_stderr(err):
            status = main(cli)
        self.assertEqual(status, 2 if error else 0, (err.getvalue(), capture.getvalue()))
        self.assertNotIn("not-in-the-file", err.getvalue() + capture.getvalue())
        return json.loads(capture.getvalue())

    def test_save_use_remove(self):
        save_json(self.settings, {"model": "sonnet", "trustedProjects": ["/preserved"]})
        self.command(
            "add",
            "local-lab",
            "--backend",
            "openai",
            "--base-url",
            "https://lab.example.com/v1",
            "--api-key-env",
            "LAB_CREDENTIAL",
            "--model",
            "qwen:8b",
            "--tool-format",
            "qwen",
            "--max-tokens",
            "1024",
            "--no-stream",
            "--temperature",
            "0",
            "--context-window",
            "16000",
            "--prices",
            "0,0",
        )
        self.assertNotIn("not-in-the-file", self.settings.read_text())
        self.assertEqual(self.command("show", "local-lab")["active"], "local-lab:qwen:8b")
        self.command("default", "local-lab")
        self.assertTrue(self.command("show")["credentialPresent"])
        cfg = Config.load(self.root, home=self.home)
        route = cfg.route()
        self.assertEqual(route.name, "local-lab:qwen:8b")
        self.assertEqual(route.key, "not-in-the-file")
        self.assertEqual((route.max_tokens, route.window), (1024, 16000))
        self.assertEqual(route.options["toolFormat"], "qwen")
        self.assertEqual(route.options["temperature"], 0)
        self.assertFalse(route.stream)
        self.command("remove", "local-lab", error=True)
        self.command("use", "ollama")
        self.command("remove", "local-lab")
        final = load_json(self.settings)
        self.assertEqual(final["trustedProjects"], ["/preserved"])
        self.assertEqual(final["profiles"], {})
        self.assertEqual(final["backend"], "ollama")

    def test_no_overwrite_or_accidental_public_key(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "not-in-the-file"}):
            args = [
                "--backend",
                "openai",
                "--model",
                "my-model",
                "--base-url",
                "http://127.0.0.1:1234/v1",
            ]
            self.command("add", "openai", *args, error=True)
            self.command("add", "studio", *args)
            before = self.settings.read_bytes()
            self.command("add", "studio", *args, error=True)
            self.command("default", "missing", error=True)
            self.command("add", "bad", "--model", "provider", error=True)
            self.command("add", "bad", *args, "--context-window", "512", error=True)
            self.assertFalse(self.command("show", "studio")["credentialPresent"])
            self.assertEqual(before, self.settings.read_bytes())

    def test_ollama_context_window_applied_to_request(self):
        self.command(
            "add", "desk", "--backend", "ollama", "--model", "qwen3:8b", "--context-window", "32000"
        )
        cfg = Config.load(self.root, home=self.home)
        for override in ([], ["--context-window", "4096"]):
            route = make_route(cfg, parser().parse_args(["--backend", "desk", *override]))
            self.assertEqual(route.window, 4096 if override else 32000)
            body = create(route).payload(Request("", []))[2]
            self.assertEqual(body["options"]["num_ctx"], route.window)
