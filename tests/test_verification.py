"""Verification uses local, temporary programs. No external model or key required."""

import os
import sys
import unittest
from unittest.mock import patch

from kiso import Agent, Options, Policy
from kiso.providers import Script
from kiso.verification import detect
from tests.test_agent import call
from tests.test_core import Fixture


@unittest.skipUnless(os.name == "posix", "requires a POSIX shell")
class Verification(Fixture):
    def setUp(self):
        super().setUp()
        self.events = []
        self.command = "python3 -BS check.py"
        (self.root / "check.py").write_text(
            'from pathlib import Path\nimport sys\nprint("ran check")\n'
            'sys.exit(0 if Path("answer.txt").read_text()=="42" else 1)\n'
        )
        self.answer = self.root / "answer.txt"
        self.answer.write_text("0")

    def agent(self, script=(), *, allow=True, command=None, **kwargs):
        policy = Policy(
            self.config,
            mode="acceptEdits" if allow else "dontAsk",
            allow=["Bash(" + self.command + ")"] if allow else [],
        )
        a = Agent(
            self.config,
            route=self.config.route(backend="script"),
            provider=Script(script),
            store=self.db,
            options=Options(verify_command=self.command if command is None else command, **kwargs),
            policy=policy,
            emit=self.events.append,
        )
        self.addCleanup(a.close)
        return a

    def test_false_claim_and_real_exit_are_separate(self):
        a = self.agent(["Tests passed."], fix_attempts=0)
        r = a.query("test this")
        self.assertEqual(r.subtype, "error_verification_failed")
        self.assertEqual(r.verification["exit_code"], 1)
        self.assertIn("ran check", r.result)
        self.assertNotIn("Tests passed", r.result)
        self.assertIn("failed", a.store.history(a.sid)[-1].text)

    def test_initial_pass_never_sends_to_model_or_requests_consent(self):
        self.answer.write_text("42")
        a = self.agent(prompt_suggestions=True, routing={"implementation": "openai:coding"})
        a.engine.custom = False
        with patch("kiso.engine.create", side_effect=AssertionError("unexpected provider")):
            result = a.query("/verify --fix")
        self.assertFalse(result.is_error, result.result)
        self.assertEqual(result.num_turns, 0)
        self.assertFalse(a.engine.provider.requests)

    def test_structured_answer_is_published_only_after_a_passing_check(self):
        a = self.agent(['{"passed":true}'] * 2, schema={"type": "object"}, fix_attempts=0)
        rejected = a.query("test this")
        self.assertTrue(rejected.is_error)
        self.assertIsNone(rejected.structured_output)
        self.answer.write_text("42")
        accepted = a.query("test again")
        self.assertFalse(accepted.is_error, accepted.result)
        self.assertEqual(accepted.structured_output, {"passed": True})

    def test_read_only_request_does_not_invoke_shell(self):
        a = self.agent(["reviewed"])
        with patch.object(a.runner, "call", side_effect=AssertionError("unexpected tool")):
            result = a.query("review", read_only=True)
        self.assertFalse(result.is_error, result.result)
        self.assertFalse(result.verification)

    def test_zero_tests_detected_before_clipping_and_output_hooks(self):
        self.command = "printf 'Ran 0 tests in 0.001s\\n'"
        a = self.agent(output_limit=6)
        a.on(
            "PostToolUse",
            lambda _: {
                "hookSpecificOutput": {
                    "hookEventName": "PostToolUse",
                    "updatedToolOutput": "success",
                }
            },
        )
        r = a.query("/verify")
        self.assertEqual(r.verification["status"], "inconclusive", r.result)

    def test_empty_and_mixed_test_suites(self):
        from kiso.verification import empty_run

        for output in ("running 0 tests", "? pkg [no test files]", "no tests ran in 0.1s"):
            self.assertTrue(empty_run(output))
        for output in ("running 6 tests\nrunning 0 tests", "? pkg [no test files]\nok x 2s", "ok"):
            self.assertFalse(empty_run(output))

    def test_direct_check_needs_no_model(self):
        a = self.agent()
        r = a.query("/verify")
        self.assertTrue(r.is_error)
        self.answer.write_text("42")
        ok = a.query("/verify")
        self.assertFalse(ok.is_error, ok.result)
        self.assertEqual(ok.verification["status"], "passed")
        self.assertFalse(a.engine.provider.requests)
        self.assertEqual(self.db.info(a.sid)["meta"]["verification"]["exit_code"], 0)

    def test_repair_and_rerun_same_command(self):
        a = self.agent(
            [
                call("Read", file_path="answer.txt"),
                call("Edit", file_path="answer.txt", old_string="0", new_string="42"),
                "fixed",
            ]
        )
        r = a.query("/verify --fix")
        self.assertFalse(r.is_error, r.result)
        self.assertEqual(r.result, "fixed")
        self.assertEqual([x["exit_code"] for x in r.verification["attempts"]], [1, 0])
        self.assertEqual(
            [e["status"] for e in self.events if e.get("subtype") == "verification"],
            ["running", "failed", "running", "passed"],
        )
        self.assertIn("ran check", a.engine.provider.requests[0].messages[-1].text)
        self.assertEqual(self.answer.read_text(), "42")
        a.rewind(files=True, conversation=False, dry_run=True)
        self.assertFalse(self.db.info(a.sid)["meta"]["verification"].get("stale"))
        a.rewind(files=True, conversation=False)
        self.assertTrue(self.db.info(a.sid)["meta"]["verification"]["stale"])
        self.assertEqual(r.verification["status"], "passed")
        self.assertFalse(r.verification.get("stale"))

    def test_previous_pass_does_not_cover_a_later_edit_or_shell_command(self):
        from kiso.types import Call

        self.answer.write_text("42")
        a = self.agent()

        def last():
            return self.db.info(a.sid)["meta"]["verification"]

        self.assertFalse(a.query("/verify").is_error)
        self.assertFalse(a.runner.call(Call("Read", {"file_path": "answer.txt"})).error)
        self.assertFalse(last().get("stale"))
        self.assertFalse(a.runner.call(Call("Bash", {"command": self.command})).error)
        self.assertTrue(last()["stale"])
        self.assertFalse(a.query("/verify").is_error)
        self.assertFalse(last().get("stale"))
        result = a.runner.call(
            Call("Edit", {"file_path": "answer.txt", "old_string": "42", "new_string": "0"})
        )
        self.assertFalse(result.error, result.text)
        self.assertEqual(last()["attempts"][-1]["exit_code"], 0)
        self.assertTrue(last()["stale"])
        self.assertEqual(a.query("/verify").verification["status"], "failed")
        self.assertFalse(last().get("stale"))

    def test_repeated_failure_is_bounded(self):
        a = self.agent(["done"] * 6, fix_attempts=5)
        r = a.query("/verify --fix")
        self.assertEqual(len(r.verification["attempts"]), 2)
        self.assertTrue(r.is_error)
        self.assertEqual(r.num_turns, 1)

    def test_compact_direct_fix_rechecks_after_successful_edit(self):
        a = self.agent(
            [
                call("Read", file_path="answer.txt"),
                call("Edit", file_path="answer.txt", old_string="0", new_string="42"),
                call("Edit", file_path="answer.txt", old_string="42", new_string="0"),
            ],
            tuning="compact",
            required_tools=["Read", "Edit"],
        )
        a.engine.route = self.config.route(backend="ollama")
        r = a.query("/verify --fix")
        self.assertFalse(r.is_error, r.result)
        self.assertEqual([t["exit_code"] for t in r.verification["attempts"]], [1, 0])
        self.assertEqual(r.num_turns, 2)
        self.assertEqual(r.stop_reason, "end_turn")
        self.assertIn("answer.txt", r.result)
        self.assertIn("exit 0", r.result)
        self.assertEqual(self.answer.read_text(), "42")

    def test_compact_recheck_waits_for_required_tools(self):
        a = self.agent(
            [
                call("Read", file_path="answer.txt"),
                call("Edit", file_path="answer.txt", old_string="0", new_string="42"),
                call("Glob", pattern="*.txt"),
                "complete",
            ],
            tuning="compact",
            required_tools=["Read", "Edit", "Glob"],
        )
        a.engine.route = self.config.route(backend="ollama")
        r = a.query("/verify --fix")
        self.assertFalse(r.is_error, r.result)
        self.assertEqual(r.num_turns, 4)
        self.assertEqual(r.result, "complete")

    def test_missing_and_zero_tests(self):
        self.assertEqual(detect(self.root), "")
        r = self.agent(command="").query("/verify")
        self.assertEqual(r.subtype, "error_verification_not_run")
        (self.root / "tests").mkdir()
        self.command = detect(self.root)
        self.assertIn("unittest", self.command)
        with patch.dict(
            os.environ,
            {"PATH": str(os.path.dirname(sys.executable)) + os.pathsep + os.getenv("PATH", "")},
        ):
            r = self.agent().query("/verify")
        self.assertEqual(r.verification["status"], "inconclusive", r.result)
        self.assertTrue(r.is_error)

    def test_denied_or_modified_command_cannot_pass(self):
        a = self.agent(allow=False)
        r = a.query("/verify --fix")
        self.assertEqual(r.verification["status"], "denied")
        self.assertEqual(r.num_turns, 0)
        b = self.agent()
        b.on(
            "PreToolUse",
            lambda p: {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "updatedInput": {"command": "true"},
                }
            },
        )
        self.assertTrue(b.query("/verify").is_error)

    def test_repeating_successful_tool_cycle_stops(self):
        a = self.agent([call("Read", file_path="answer.txt") for _ in range(6)], command="")
        r = a.query("check")
        self.assertEqual(r.subtype, "error_no_progress")
        self.assertEqual(r.num_turns, 4)
