"""Local terminal input helpers tested with isolated child processes."""

import base64
import contextlib
import os
import shlex
import sys
from unittest.mock import patch

from kiso import KisoError
from kiso.jobs import run_process
from kiso.terminal_io import clipboard_image, edit_draft
from tests.test_core import Fixture


class TerminalInput(Fixture):
    def fixture(self, data):
        return patch(
            "kiso.terminal_io._clipboard_commands",
            return_value=[
                [sys.executable, "-S", "-c", f"import sys; sys.stdout.buffer.write({data!r})"]
            ],
        )

    def test_clipboard_only_accepts_an_image(self):
        raw = b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR"
        with self.fixture(raw):
            media = clipboard_image(self.config, [])
            self.assertEqual(media.mime, "image/png")
            self.assertEqual(base64.b64decode(media.data), raw)
            with self.assertRaisesRegex(KisoError, "4 枚"):
                clipboard_image(self.config, [media] * 4)
            with (
                patch("kiso.terminal_io.MAX_MEDIA", len(raw) * 2 - 1),
                self.assertRaisesRegex(KisoError, "exceeds"),
            ):
                clipboard_image(self.config, [media])
        for value in (b"!echo hello", b"%PDF-not-an-image", b"GIF89a", b""):
            with self.fixture(value), self.assertRaisesRegex(KisoError, "クリップボード"):
                clipboard_image(self.config, [])
        with (
            patch("kiso.terminal_io._clipboard_commands", return_value=[]),
            self.assertRaisesRegex(KisoError, "@"),
        ):
            clipboard_image(self.config, [])

    def test_binary_reader_enforces_size_and_timeout(self):
        def capture(command, timeout=3):
            return run_process(
                [sys.executable, "-S", "-c", command],
                cwd=self.root,
                env={},
                binary=True,
                limit=256,
                timeout=timeout,
            )

        payload = bytes(range(256))
        self.assertEqual(capture(f"import sys;sys.stdout.buffer.write({payload!r})"), (0, payload))
        with self.assertRaisesRegex(KisoError, "exceeds"):
            capture("import sys;sys.stdout.buffer.write(b'x'*1000000)")
        with self.assertRaisesRegex(KisoError, "timed out"):
            capture("import time;time.sleep(5)", timeout=0.05)

    @contextlib.contextmanager
    def external_editor(self, script):
        path = self.home / "fake editor.py"
        path.write_text(script, encoding="utf-8")
        env = {
            "VISUAL": shlex.join([sys.executable, "-S", str(path)]),
            "EDITOR": "nonexistent",
            "OPENAI_API_KEY": "secret",
        }
        with patch.dict(os.environ, env):
            yield

    def test_editor_temp_file_and_environment(self):
        with self.external_editor("""
import os, pathlib, sys
p=pathlib.Path(sys.argv[-1])
assert p.read_text(encoding="utf-8")=="依頼"
assert "OPENAI_API_KEY" not in os.environ
assert os.name != "posix" or p.stat().st_mode & 0o777 == 0o600
p.write_text("変更\\n"+str(p)+"\\n",encoding="utf-8")
"""):
            result = edit_draft(self.config, "依頼")
        title, filename = result.splitlines()
        self.assertEqual(title, "変更")
        from pathlib import Path

        self.assertFalse(Path(filename).exists())
        self.assertFalse(Path(filename).parent.exists())
        self.assertFalse(list(self.root.iterdir()))

    def test_editor_failures_leave_original_draft(self):
        with patch.dict(os.environ, {"VISUAL": "", "EDITOR": ""}), self.assertRaises(KisoError):
            edit_draft(self.config, "test")
        for script in (
            "raise SystemExit(5)",
            "import pathlib,sys;pathlib.Path(sys.argv[1]).write_text('a'*200001)",
        ):
            with self.external_editor(script), self.assertRaises(KisoError):
                edit_draft(self.config, "test")
