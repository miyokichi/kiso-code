import json
import os
import tempfile
import unittest
from pathlib import Path

from kiso.config import Config
from kiso.files import Files
from kiso.permissions import Policy, Rule, match_path
from kiso.schema import Invalid, check_schema, validate
from kiso.search import Search
from kiso.storage import Store
from kiso.tasks import Tasks
from kiso.types import Call, Message
from kiso.util import Denied, KisoError, split_list


class Fixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.root, self.home = base / "repo", base / "user"
        self.root.mkdir()
        self.config = Config.load(self.root, home=self.home)
        self.policy = Policy(self.config)
        self.db = Store(self.home)
        self.sid = self.db.new(self.root)
        self.files = Files(self.policy, self.db)
        self.files.checkpoint = self.db.checkpoint(self.sid, "start")

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()


class TestFiles(Fixture):
    def test_exact_and_stale(self):
        p = self.root / "a"
        p.write_bytes(b"x\r\nx\r\n")
        p.chmod(0o754)
        a = {"file_path": "a", "old_string": "x", "new_string": "y"}
        with self.assertRaisesRegex(KisoError, "Read"):
            self.files.edit("Edit", a)
        self.files.read(a)
        with self.assertRaisesRegex(KisoError, "2 matches"):
            self.files.edit("Edit", a)
        self.files.edit("Edit", dict(a, replace_all=True))
        self.assertEqual(p.read_bytes(), b"y\r\ny\r\n")
        self.assertEqual(p.stat().st_mode & 0o777, 0o754)
        p.write_text("outside")
        with self.assertRaisesRegex(KisoError, "Read"):
            self.files.edit("Write", {"file_path": "a", "content": "z"})
        self.assertEqual(p.read_text(), "outside")

    def test_batch_rollback(self):
        p = self.root / "a"
        p.write_text("foo")
        self.files.read({"file_path": "a"})
        with self.assertRaisesRegex(KisoError, "not found"):
            self.files.edit(
                "MultiEdit",
                {
                    "file_path": "a",
                    "edits": [
                        {"old_string": "foo", "new_string": "bar"},
                        {"old_string": "absent", "new_string": "q"},
                    ],
                },
            )
        self.assertEqual(p.read_text(), "foo")

    def test_notebook(self):
        p = self.root / "n.ipynb"
        p.write_text(
            json.dumps(
                {
                    "cells": [
                        {
                            "cell_type": "code",
                            "id": "c",
                            "source": ["1+1"],
                            "outputs": [{"text": ["2"]}],
                            "execution_count": 1,
                        }
                    ]
                }
            )
        )
        self.assertIn("1+1", self.files.read({"file_path": str(p)}).text)
        self.files.edit(
            "NotebookEdit", {"notebook_path": str(p), "cell_id": "c", "new_source": "2+2"}
        )
        self.assertEqual(json.loads(p.read_text())["cells"][0]["outputs"], [])

    def test_checkpoint_preflight(self):
        cp = self.files.checkpoint
        p = self.root / "a"
        p.write_text("old")
        self.files.read({"file_path": "a"})
        self.files.edit("Write", {"file_path": "a", "content": "one"})
        self.files.edit("Write", {"file_path": "b", "content": "extra"})
        self.files.edit("Write", {"file_path": "a", "content": "two"})
        p.write_text("human")
        with self.assertRaisesRegex(KisoError, "External changes"):
            self.db.rewind(self.sid, cp, verify=self.policy.resolve)
        self.assertEqual(p.read_text(), "human")
        self.assertTrue((self.root / "b").exists())
        p.write_text("two")
        self.db.rewind(self.sid, cp, verify=self.policy.resolve)
        self.assertEqual(p.read_text(), "old")
        self.assertFalse((self.root / "b").exists())

    def test_glob_and_grep(self):
        (self.root / "src").mkdir()
        for name in ("src/keep.py", "src/excluded.py", "test.py", "a.log", ".env", "skip.py"):
            (self.root / name).write_text("first\nMatch\nあと")
        (self.root / ".gitignore").write_text("*.log\nskip.py\n")
        search = Search(Policy(self.config, deny=["Read(**/excluded.py)"]))
        self.assertCountEqual(
            search.glob({"pattern": "**/*.py"}).text.splitlines(), ["src/keep.py", "test.py"]
        )
        out = search.grep({"pattern": "match", "-i": True, "output_mode": "content", "-A": 1}).text
        self.assertIn("src/keep.py:2:Match", out)
        self.assertIn("test.py-3-あと", out)
        for name in ("skip.py", "excluded.py", ".env", "a.log"):
            self.assertNotIn(name, out)
        self.assertIn("test.py", search.grep({"pattern": "first.*Match", "multiline": True}).text)

    def test_escape(self):
        p = self.root / "sym"
        target = self.home / "secret"
        target.write_text("password")
        p.symlink_to(target)
        for name in ("../user/secret", "sym", str(self.home), ".git/config"):
            with self.assertRaises(Denied):
                self.files.read({"file_path": name})
        self.assertNotIn("sym", Search(self.policy).glob({"pattern": "*"}).text)

    def test_images(self):
        (self.root / "a.png").write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(30))
        self.assertEqual(self.files.read({"file_path": "a.png"}).media[0].mime, "image/png")


class TestPolicy(Fixture):
    def test_shell_rules(self):
        p = Policy(self.config, allow=["Bash(git status *)"], deny=["Bash(git push *)"])
        for cmd, action in (
            ("git status", "allow"),
            ("git status --short", "allow"),
            ("git statusXXX", "ask"),
            ("git status ; git push", "deny"),
            ("git status && foo", "ask"),
            ("git status $(echo wow)", "ask"),
            ("git push -f", "deny"),
        ):
            self.assertEqual(p.decision("Bash", {"command": cmd}).action, action, cmd)
        self.assertEqual(Rule.parse("Bash(ls:*)").pattern, "ls *")
        self.assertEqual(
            split_list("Read Bash(git diff *) Edit,Glob"),
            ["Read", "Bash(git diff *)", "Edit", "Glob"],
        )
        self.assertTrue(match_path("src/**/*.py", "src/f.py"))
        self.assertFalse(match_path("src/*.py", "src/bar/f.py"))

    def test_precedence_and_inheritance(self):
        p = Policy(
            self.config,
            mode="acceptEdits",
            allow=["Edit"],
            ask=["Edit(/app/**)"],
            deny=["Edit(/app/x)"],
        )
        self.assertEqual(p.decision("Write", {"file_path": "app/x"}).action, "deny")
        self.assertEqual(p.decision("Write", {"file_path": "app/y"}).action, "ask")
        self.assertEqual(p.decision("Edit", {"file_path": "y"}).action, "allow")
        self.assertEqual(p.decision("Edit", {"file_path": ".claude/settings.json"}).action, "ask")
        p.set_mode("plan")
        c = p.child(mode="bypassPermissions")
        self.assertEqual(c.decision("Write", {"file_path": "a"}).action, "deny")
        with self.assertRaises(Denied):
            c.set_mode("default")
        child = p.child(tools=["Read"]).child(tools=["Bash"])
        self.assertFalse(child.visible("Bash"))
        self.assertFalse(child.visible("Read"))

    def test_deny_symlink(self):
        (self.root / "link").symlink_to(self.root / "private")
        p = Policy(self.config, deny=["Read(private)"])
        self.assertFalse(p.readable("link"))
        self.assertFalse(p.readable(".env"))


class TestState(Fixture):
    def test_repair_fork_and_summary(self):
        self.db.append(self.sid, Message("user", "foo"))
        self.db.append(self.sid, Message("assistant", calls=[Call("Bash", {}, id="c")]))
        self.db.repair(self.sid)
        self.db.repair(self.sid)
        self.assertEqual(len(self.db.history(self.sid)), 3)
        self.assertTrue(self.db.history(self.sid)[2].error)
        new = self.db.fork(self.sid, "branch")
        self.db.append(new, Message("user", "summary"), "summary")
        self.assertEqual(len(self.db.history(new)), 1)
        self.assertEqual(len(self.db.history(new, full=True)), 4)
        self.assertEqual(self.db.resolve(self.root, "branch"), new)
        self.assertEqual(len(self.db.history(self.sid)), 3)

    def test_lease(self):
        if os.name != "posix":
            self.skipTest("POSIX locks")
        with self.db.lease(self.sid), self.assertRaises(KisoError), self.db.lease(self.sid):
            self.fail("concurrent session writer")

    def test_tasks(self):
        t = Tasks(self.db, self.sid)
        t.create(subject="one")
        t.create(subject="two")
        t.update("2", addBlockedBy=["1"])
        self.assertEqual(t.get("1")["blocks"], ["2"])
        with self.assertRaises(KisoError):
            t.update("1", addBlockedBy=["2"])
        with self.assertRaises(KisoError):
            t.update("2", status="in_progress")
        t.update("1", status="completed")
        t.update("2", status="in_progress")
        self.assertEqual(t.get("2")["status"], "in_progress")

    def test_schema(self):
        s = {
            "type": "object",
            "$defs": {"int": {"type": "integer", "minimum": 1}},
            "properties": {"items": {"type": "array", "items": {"$ref": "#/$defs/int"}}},
            "required": ["items"],
            "additionalProperties": False,
        }
        check_schema(s)
        validate({"items": [1, 2]}, s)
        for x in ({}, {"items": [True]}, {"items": [0]}, {"items": [], "a": 1}):
            with self.assertRaises(Invalid):
                validate(x, s)
        with self.assertRaises(KisoError):
            check_schema({"unsupported": True})

    def test_bounded_patterns(self):
        s = {"type": "array", "items": {"type": "string", "pattern": "^[a-z]+$"}}
        validate(["a", "bc", "xyz"] * 200, s)
        with self.assertRaisesRegex(Invalid, "pattern"):
            validate(["invalid!"], s)
        import subprocess
        from unittest.mock import patch

        with (
            patch("kiso.schema.subprocess.run", side_effect=subprocess.TimeoutExpired("worker", 2)),
            self.assertRaisesRegex(KisoError, "time limit"),
        ):
            validate(["a"], s)
