"""Show only verified edits from the selected session, even without Git."""

from unittest.mock import patch

from kiso import Agent, KisoError, Policy
from kiso.commands import review_prompt, run_recipe
from kiso.diffs import format_diff, session_diff, split_git
from kiso.providers import Script
from tests.test_core import Fixture


class TestSessionDiff(Fixture):
    def report(self, checkpoint=None, *, policy=None):
        return session_diff(self.db, self.sid, policy or self.policy, checkpoint)

    def write(self, name, content):
        self.files.edit("Write", {"file_path": name, "content": content})

    def test_session_and_turn_edits_when_the_file_changed_again(self):
        first = self.files.checkpoint
        self.write("hello.txt", "alpha\n")
        self.write("hello.txt", "beta\n")
        self.files.checkpoint = second = self.db.checkpoint(self.sid, "second")
        self.write("hello.txt", "gamma\n")
        self.write("別.txt", "行")
        whole = self.report()
        self.assertEqual(whole["files"][0]["edits"], 3)
        self.assertIn("+gamma", format_diff(whole))
        self.assertNotIn("beta", format_diff(whole))
        initial = self.report(first)
        self.assertEqual(len(initial["files"]), 1)
        self.assertIn("+beta", format_diff(initial))
        self.assertNotIn("alpha", format_diff(initial))
        self.assertNotIn("gamma", format_diff(initial))
        latest = self.report(str(second))
        self.assertIn("-beta", format_diff(latest))
        self.assertIn("No newline at end of file", format_diff(latest))
        self.assertEqual((latest["files"][0]["added"], latest["files"][0]["removed"]), (1, 1))
        (self.root / "hello.txt").write_text("unrelated target", encoding="utf-8")
        self.assertNotIn("unrelated target", format_diff(self.report()))
        self.assertEqual(self.report(second)["files"][0]["state"], "unavailable")
        self.assertEqual(self.report(first), initial)
        (self.root / "hello.txt").unlink()
        self.assertEqual(self.report()["files"][0]["state"], "unavailable")

    def test_concurrent_edit_and_hidden_paths(self):
        initial = self.files.checkpoint
        self.write("file", "first edit")
        (self.root / "file").write_text("externally changed")
        self.files.read({"file_path": "file"})
        self.files.checkpoint = last = self.db.checkpoint(self.sid, "last")
        self.write("file", "last edit")
        self.assertEqual(self.report()["files"][0]["state"], "unavailable")
        self.assertNotIn("externally changed", format_diff(self.report(initial)))
        self.assertIn("+last edit", format_diff(self.report(last)))
        hidden = Policy(self.config, deny=["Read(./file)"])
        self.assertEqual(self.report(policy=hidden)["files"], [])
        self.assertEqual(self.report(policy=Policy(self.config, tools=""))["files"], [])

    def test_before_image_is_not_exposed_through_replaced_path(self):
        self.write("change", "visible")
        saved = self.root / "change"
        current = self.root / "current"
        saved.rename(current)
        try:
            saved.symlink_to(current)
        except OSError:
            self.skipTest("No symlink support")
        self.assertEqual(self.report()["files"], [])

    def test_encoding_unchanged_truncation_and_undo(self):
        target = self.root / "utf16.txt"
        target.write_bytes("最初\r\n".encode("utf-16"))
        self.files.read({"file_path": str(target)})
        self.write(target.name, "今\n")
        text = format_diff(self.report())
        self.assertIn("-最初\n+今", text)
        self.write(target.name, "最初\n")
        self.assertEqual(self.report()["files"][0]["state"], "unchanged")
        self.write("new", "x" * 4096)
        with patch("kiso.diffs.MAX_TEXT", 1000):
            self.assertTrue(self.report()["truncated"])
        with patch("kiso.diffs.MAX_PATHS", 1):
            self.assertEqual(len(self.report()["files"]), 1)
            self.assertTrue(self.report()["truncated"])
        self.db.rewind(self.sid, self.files.checkpoint, verify=lambda _: None, conversation=False)
        self.assertEqual(self.report()["files"], [])
        self.assertFalse((self.root / "new").exists())

    def test_foreign_session_and_invalid_ids(self):
        foreign = self.db.new(self.root)
        other = self.db.checkpoint(foreign, "other")
        for value in ("abc", -1, 0, other, 2**63):
            with self.subTest(value=value), self.assertRaises(KisoError):
                self.report(value)
        with self.db.lease(self.sid), self.assertRaisesRegex(KisoError, "busy"):
            self.report()

    def test_split_git_handles_spaces(self):
        sections = list(
            split_git(
                "diff --git a/a b b/a b\n--- a/a b\n+++ b/a b\n@@ -1 +1 @@\n-foo\n+bar\n"
                "diff --git a/c b/c\n--- a/c\n+++ /dev/null\n@@ -1 +0,0 @@\n-removed\n"
            )
        )
        self.assertEqual([entry["path"] for entry in sections], ["a b", "c"])
        self.assertEqual((sections[0]["added"], sections[0]["removed"]), (1, 1))

    def test_review_uses_only_selected_readable_edits(self):
        self.write("visible", "permitted")
        self.write("hidden", "do not send")
        policy = Policy(self.config, deny=["Read(./hidden)"])
        provider = Script(["reviewed"])
        with Agent(
            self.config, provider=provider, store=self.db, resume=self.sid, policy=policy
        ) as a:
            result = run_recipe(a, "review", f"--session {self.files.checkpoint}")
            self.assertEqual(result.result, "reviewed")
            request = provider.requests[-1]
            self.assertIn("+permitted", request.messages[-1].text)
            self.assertNotIn("do not send", request.messages[-1].text)
            self.assertNotIn("Edit", [tool.name for tool in request.tools])
            for raw in (
                "--base",
                "--base --fix",
                "--session --base main",
                "--session not-a-number",
            ):
                with self.assertRaises(KisoError):
                    review_prompt(a, raw)

    def test_agent_api_is_readonly(self):
        with Agent(
            self.config, route=self.config.route(backend="demo"), store=self.db, resume=self.sid
        ) as a:
            self.write("test", "change")
            self.assertIn("+change", a.diff()["files"][0]["diff"])
            self.assertFalse(a.store.history(a.sid))
            self.assertEqual((self.root / "test").read_text(), "change")
