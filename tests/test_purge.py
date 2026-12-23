import contextlib
import io
import json
import os
from pathlib import Path
from unittest.mock import patch

from kiso.cli import main
from kiso.purge import apply, preview
from kiso.types import Message
from kiso.util import KisoError, digest

from .test_core import Fixture


class Purge(Fixture):
    def setUp(self):
        super().setUp()
        self.second = self.root.parent / "second"
        self.second.mkdir()
        self.b = self.db.new(self.second)
        self.child = self.db.new(self.root, parent=self.sid, kind="agent")
        self.db.append(self.sid, Message("user", "hidden prompt"))
        self.db.append(self.b, Message("user", "keep me"))
        self.files.edit("Write", {"file_path": "code.py", "content": "outside state"})
        self.worker = self.home / "workers" / self.sid
        self.worker.mkdir(parents=True)
        self.memory = self.home / "projects" / digest(str(self.root).encode())[:20] / "memory"
        self.memory.mkdir(parents=True)
        self.note = self.memory / "MEMORY.md"
        self.note.write_text("sensitive notes")
        self.log = self.worker / "events.jsonl"
        self.log.write_text("sensitive log")
        (self.worker / "personal.txt").write_text("personal")
        (self.home / "credentials.json").write_text("{}")

    def cli(self, *args, rc=0):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(
                main(
                    [
                        "purge",
                        "--home",
                        str(self.home),
                        "--cwd",
                        str(self.root),
                        "--output-format",
                        "json",
                        *args,
                    ]
                ),
                rc,
            )
        self.assertNotIn("sensitive", out.getvalue())
        self.assertNotIn("hidden prompt", out.getvalue())
        return json.loads(out.getvalue())

    def test_preview_target_and_apply(self):
        before = self.cli("--dry-run")
        self.assertEqual(self.cli(), before)
        self.assertEqual({r["id"] for r in before["sessions"]}, {self.sid, self.child})
        self.assertTrue(before["dry_run"])
        self.assertTrue(self.log.exists())
        self.assertTrue(self.note.exists())
        self.assertFalse(self.cli(str(self.root), "--yes")["dry_run"])
        self.assertFalse(self.log.exists())
        self.assertFalse(self.note.exists())
        self.assertFalse(self.db.sessions(self.root, include_agents=True))
        self.assertFalse(self.db.rows("SELECT * FROM changes"))
        self.assertFalse(self.db.rows("SELECT * FROM checkpoints"))
        self.assertFalse(self.db.rows("SELECT * FROM messages WHERE sid=?", self.sid))
        self.assertEqual(self.db.history(self.b)[0].text, "keep me")
        self.assertEqual((self.root / "code.py").read_text(), "outside state")
        self.assertTrue((self.home / "credentials.json").exists())
        self.assertTrue((self.worker / "personal.txt").exists())
        self.assertEqual(self.cli("--dry-run", rc=1)["sessions"], [])

    def test_keep_notes_and_purge_all(self):
        self.cli("--keep-memory", "--all", "--yes")
        self.assertFalse(self.db.rows("SELECT * FROM sessions"))
        self.assertTrue(self.note.exists())
        self.cli("--all", "--yes")
        self.assertFalse(self.note.exists())

    def test_locks_and_running_worker(self):
        with self.db.lease(self.sid), self.assertRaisesRegex(KisoError, "busy"):
            apply(preview(self.home, self.root))
        with self.db.write() as conn:
            conn.execute(
                "INSERT INTO workers VALUES(?,?,?,?)", (self.sid, os.getpid(), "running", "{}")
            )
        with self.assertRaisesRegex(KisoError, "running worker"):
            apply(preview(self.home, self.root))
        self.assertTrue(self.log.is_file())
        self.assertEqual(self.db.history(self.sid)[0].text, "hidden prompt")

    def test_change_during_confirmation(self):
        plan = preview(self.home, self.root)
        self.note.write_text("notes changed after plan")
        with self.assertRaisesRegex(KisoError, "state changed"):
            apply(plan)
        plan = preview(self.home, self.root)
        self.db.append(self.sid, Message("user", "new instruction"))
        with self.assertRaisesRegex(KisoError, "state changed"):
            apply(plan)
        self.assertTrue(self.log.exists())
        self.assertEqual(len(self.db.history(self.sid)), 2)

    def test_io_failure_rolls_back_staged_files(self):
        rename = Path.rename

        def fail(path, dst):
            if path == self.note:
                raise OSError("synthetic cleanup failure")
            return rename(path, dst)

        with patch.object(Path, "rename", fail), self.assertRaisesRegex(OSError, "synthetic"):
            apply(preview(self.home, self.root))
        self.assertEqual(self.log.read_text(), "sensitive log")
        self.assertEqual(self.note.read_text(), "sensitive notes")
        self.assertEqual(self.db.history(self.sid)[0].text, "hidden prompt")
        self.assertFalse(list(self.home.glob(".purge-*")))

    def test_never_traverse_links(self):
        link = self.memory / "outside.md"
        try:
            link.symlink_to(self.root / "code.py")
        except OSError:
            self.skipTest("symlinks not available")
        with self.assertRaisesRegex(KisoError, "symbolic link"):
            preview(self.home, self.root)
        link.unlink()
        (self.memory / "agents").symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(KisoError, "state link"):
            preview(self.home, self.root)
        self.assertEqual((self.root / "code.py").read_text(), "outside state")

    def test_no_state_is_non_destructive(self):
        empty = self.root / "no-state"
        self.assertFalse(preview(empty, self.root).sessions)
        self.assertFalse(empty.exists())
