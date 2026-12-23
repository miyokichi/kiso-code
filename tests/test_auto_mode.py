import contextlib
import io
import json

from kiso import Agent, Call, Config, Policy
from kiso.auto_mode import effective
from kiso.cli import main
from kiso.providers import Script
from kiso.util import KisoError, load_json, save_json

from .test_core import Fixture


class AutoMode(Fixture):
    def test_suspend_wide_shell_grants_only_in_auto(self):
        args = {"command": "echo hello"}
        for rule in ("Bash", "Bash(*)", "Bash(echo *)", "*"):
            policy = Policy(self.config, mode="auto", allow=[rule])
            self.assertEqual(policy.decision("Bash", args).action, "ask")
            policy.set_mode("default")
            self.assertEqual(policy.decision("Bash", args).action, "allow")
        policy = Policy(self.config, mode="auto", allow=["Bash(echo hello)"])
        self.assertEqual(policy.decision("Bash", args).action, "allow")
        self.config.data["autoMode"] = {"classifyAllShell": True}
        strict = Policy(self.config, mode="auto", allow=["Bash(echo hello)"])
        self.assertEqual(strict.decision("Bash", args).action, "ask")
        self.assertEqual(strict.child().decision("Bash", args).action, "ask")

    def test_classifier_guidance_and_hard_permissions(self):
        self.config.data = {
            "autoClassifier": True,
            "autoMode": {
                "classifyAllShell": True,
                "hard_deny": ["$defaults", "Do not run pwd."],
                "environment": ["A test project."],
            },
        }
        provider = Script(['{"allow":false}'])
        policy = Policy(self.config, mode="auto", allow=["Bash(pwd)"], deny=["Bash(whoami)"])
        with Agent(self.config, provider=provider, policy=policy, store=self.db) as agent:
            agent.on(
                "PreToolUse", lambda data: {"hookSpecificOutput": {"permissionDecision": "allow"}}
            )
            self.assertTrue(agent.runner.call(Call("Bash", {"command": "pwd"})).error)
            self.assertTrue(agent.runner.call(Call("Bash", {"command": "whoami"})).error)
        self.assertEqual(len(provider.requests), 1)
        self.assertIn("Do not run pwd.", provider.requests[0].system)
        self.assertIn("A test project.", provider.requests[0].system)
        self.assertIn("Publication", provider.requests[0].system)

    def test_untrusted_classifier_settings_even_after_project_trust(self):
        save_json(
            self.root / ".kiso/settings.json",
            {"autoClassifier": True, "autoMode": {"allow": ["every command"]}},
        )
        cfg = Config.load(self.root, home=self.home, trust=True)
        self.assertNotIn("autoClassifier", cfg.data)
        self.assertNotIn("autoMode", cfg.data)
        for bad in ({"allow": "all"}, {"classifyAllShell": 1}, {"hard_deny": [{}]}):
            with self.assertRaises(KisoError):
                effective(bad)

    def test_config_default_and_reset(self):
        path = self.home / "settings.json"
        save_json(
            path,
            {
                "autoClassifier": True,
                "autoMode": {"soft_deny": ["expensive operation"]},
                "backend": "demo",
            },
        )

        def invoke(*args):
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                self.assertEqual(
                    main(["auto-mode", *args, "--cwd", str(self.root), "--home", str(self.home)]), 0
                )
            return json.loads(stream.getvalue())

        self.assertEqual(list(invoke("defaults", "--label", "CREDEN")), ["hard_deny"])
        self.assertEqual(invoke("config")["soft_deny"], ["expensive operation"])
        self.assertTrue(invoke("critique")["warnings"])
        self.assertFalse(invoke("reset", "--dry-run")["reset"])
        self.assertIn("autoMode", load_json(path))
        self.assertTrue(invoke("reset", "--yes")["reset"])
        self.assertEqual(load_json(path), {"backend": "demo", "autoClassifier": True})
