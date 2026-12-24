import contextlib
import io
import json
import os
from unittest.mock import patch

from kiso import Agent
from kiso.bench import cases, trial
from kiso.cli import main
from kiso.providers import Script
from kiso.recipes import RECIPES
from tests.test_core import Fixture


class Onboarding(Fixture):
    def run_kiso(self, *args, rc=0):
        out, err = io.StringIO(), io.StringIO()
        with (
            patch.dict(os.environ, {"PATH": os.defpath}, clear=True),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            status = main(["--cwd", str(self.root), "--home", str(self.home), *args])
        self.assertNotIn("secret-probe", out.getvalue() + err.getvalue())
        self.assertEqual(status, rc, (out.getvalue(), err.getvalue()))
        return out.getvalue() if status == 0 else err.getvalue()

    def test_local_setup_and_explicit_default(self):
        (self.root / ".env").write_text("OPENAI_API_KEY=secret-probe\n")
        path = self.home / "settings.json"
        with patch("urllib.request.urlopen", side_effect=AssertionError("network")):
            first = json.loads(self.run_kiso("setup", "--output-format", "json"))
            self.assertEqual(first["active"], "ollama")
            self.assertEqual(first["backends"][0]["source"], ".env")
            self.assertIn("--backend openai", first["launch"])
            self.assertFalse(path.exists())
            self.assertIn(
                "openai", self.run_kiso("setup", "use", "openai", "--output-format", "json")
            )
            self.assertEqual(json.loads(path.read_text())["backend"], "openai")
            self.assertNotIn("secret-probe", path.read_text())
            rows = json.loads(self.run_kiso("auth", "status", "--all"))["backends"]
            self.assertEqual([r["name"] for r in rows if r["configured"]], ["openai", "responses"])
            self.assertIn("未設定", self.run_kiso("setup", "use", "gemini", rc=2))
            self.assertFalse((self.home / "credentials.json").exists())

    def test_bench_is_offline_by_default_and_denies_external(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError("external")):
            report = json.loads(
                self.run_kiso("bench", "--bench-runs", "2", "--output-format", "json")
            )
            self.assertEqual(report["targets"][0]["passed"], 6)
            self.assertIn("--allow-remote-bench", self.run_kiso("bench", "openai:sample", rc=2))
            self.assertIn("bench runs", self.run_kiso("bench", "--bench-runs", "11", rc=2))
        self.assertFalse((self.root / "client.ini").exists())

    def test_bench_detects_claim_without_work(self):
        r = self.config.route(backend="demo")
        with patch("kiso.bench.fixture", return_value=Script(["done"])):
            row = trial(r, cases(0)[1], scripted=True)
        self.assertEqual(row["status"], "missing_read")
        row = trial(r, cases(0)[2], scripted=True, deny=["Edit"])
        self.assertEqual(row["status"], "denied")

    def test_guidance_requests_tools_without_weakening_checks(self):
        report = json.loads(self.run_kiso("bench", "--bench-guided", "--output-format", "json"))
        self.assertTrue(report["guided"])
        self.assertEqual(report["targets"][0]["passed"], 3)
        provider = Script(["done", "done"])
        with patch("kiso.bench.fixture", return_value=provider):
            r = self.config.route(backend="demo")
            row = trial(r, cases(0)[1], scripted=True, guided=True)
        self.assertEqual(provider.requests[0].pending_tools, ("Read", "Edit"))
        self.assertNotEqual(row["status"], "passed")

    def test_builtin_skills_are_manual_only(self):
        items = json.loads(self.run_kiso("skills", "テスト"))
        self.assertIn("test-gen", items)
        self.assertNotIn("pr-draft", items)
        with Agent(self.config, store=self.db, route=self.config.route(backend="demo")) as a:
            for skill in (
                "diagnose",
                "test-gen",
                "refactor",
                "fix-ci",
                "pr-draft",
                "explain",
                "perf",
                "a11y",
            ):
                self.assertIn(skill, RECIPES)
                self.assertIn(skill, a.extensions.available(manual=True))
                self.assertNotIn(skill, a.extensions.available())
                self.assertIn("target.py", a.invoke_skill(skill, "target.py", manual=True))
                self.assertFalse(a.runner.extra_allow)
