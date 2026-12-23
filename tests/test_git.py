import os
import shutil
import unittest

from kiso import git
from kiso.permissions import Policy
from kiso.util import KisoError

from .test_core import Fixture


@unittest.skipUnless(shutil.which("git"), "Git unavailable")
class GitReview(Fixture):
    def setUp(self):
        super().setUp()
        self.run_git("init", "-b", "main")
        self.run_git("config", "diff.noprefix", "true")

    def run_git(self, *args):
        return git.git(
            self.config,
            "-c",
            "user.name=Tests",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            *args,
        )

    def commit(self):
        self.run_git("add", "--all")
        self.run_git("commit", "-m", "baseline")

    def test_file_replaced_by_directory(self):
        old = self.root / "data"
        old.write_text("allowed baseline\n")
        self.commit()
        old.unlink()
        old.mkdir()
        (old / ".env").write_text("env marker\n")
        (old / "private").write_text("private marker\n")
        (old / "日本語 data").write_text("public example\n")
        self.run_git("add", "--all")
        policy = Policy(self.config, deny=["Read(/data/private)"])
        result = git.diff(self.config, policy=policy)
        self.assertIn("-allowed baseline", result)
        self.assertIn("+public example", result)
        self.assertIn("日本語 data", result)
        self.assertNotIn(".env", result)
        self.assertNotIn("marker", result)
        self.assertNotIn("private", result)

    def test_directory_replaced_by_file(self):
        folder = self.root / "config"
        folder.mkdir()
        (folder / "credentials.json").write_text("credential marker\n")
        (folder / "public").write_text("example\n")
        self.commit()
        shutil.rmtree(folder)
        folder.write_text("single file\n")
        self.run_git("add", "--all")
        result = git.diff(self.config, "main", policy=self.policy)
        self.assertIn("-example", result)
        self.assertIn("+single file", result)
        self.assertNotIn("marker", result)
        self.assertNotIn("credentials", result)

    def test_unborn_and_special_names(self):
        (self.root / "hello world").write_text("ordinary\n")
        (self.root / ".env").write_text("env marker\n")
        if os.name == "posix":
            (self.root / "string\nhello world").write_text("other marker\n")
            (self.root / "weird\tname").write_text("tab marker\n")
            (self.root / "[square]").write_text("brackets\n")
        self.run_git("add", "--all")
        text = git.diff(self.config, policy=self.policy)
        self.assertIn("ordinary", text)
        if os.name == "posix":
            self.assertIn("brackets", text)
        self.assertNotIn("marker", text)
        hidden = git.diff(self.config, policy=Policy(self.config, tools=""))
        self.assertIn("No readable", hidden)
        with self.assertRaises(KisoError):
            git.diff(self.config, "--help", policy=self.policy)
        with self.assertRaises(KisoError):
            git.diff(self.config, "missing", policy=self.policy)

    def test_rename_keeps_only_visible_side(self):
        (self.root / "visible").write_text("hello\n")
        self.commit()
        self.run_git("mv", "visible", "forbidden")
        result = git.diff(self.config, policy=Policy(self.config, deny=["Read(/forbidden)"]))
        self.assertIn("-hello", result)
        self.assertNotIn("forbidden", result)

    def test_local_diff_and_owned_worktree(self):
        project = self.root / "readme"
        project.write_text("start\n")
        self.commit()
        self.assertIn("clean", git.diff(self.config))
        project.write_text("finish\n")
        self.assertIn("+finish", git.diff(self.config))
        with self.assertRaises(KisoError):
            git.remove_worktree(self.config, self.root)
        target, branch = git.create_worktree(self.config, "trial")
        self.assertEqual(branch, "kiso/trial")
        with self.assertRaisesRegex(KisoError, "exists"):
            git.create_worktree(self.config, "trial")
        self.assertIn("clean worktree", git.remove_worktree(self.config, target))
        self.assertIn(branch, self.run_git("branch", "--list"))
