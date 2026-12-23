import contextlib
import os
import shutil
import subprocess
import sys
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from kiso.cli import parser
from kiso.multiplex import MonitorPane, launch
from kiso.util import KisoError, uid

from .test_core import Fixture


class TmuxTests(Fixture):
    def test_absent(self):
        events = []
        with patch.dict(os.environ, {"TMUX": ""}):
            pane = MonitorPane(
                SimpleNamespace(options=SimpleNamespace(teammate_mode="tmux"), emit=events.append),
                "test",
            )
            self.assertIsNone(pane.process)
            self.assertIn("in-process", events[-1]["message"])
            pane.close()
        ns = parser().parse_args(["--tmux"])
        with self.assertRaisesRegex(KisoError, "worktree"):
            launch(self.config, ns, [])

    @unittest.skipUnless(shutil.which("tmux") and shutil.which("git"), "optional tmux & git")
    def test_pane_and_window(self):
        # Private socket only. No interaction with the user's tmux server.
        name = "kiso-ci-" + uid()[:8]

        def tmux(*args, check=True):
            return subprocess.run(
                ["tmux", "-L", name, "-f", os.devnull, *args],
                text=True,
                capture_output=True,
                timeout=5,
                check=check,
            ).stdout.strip()

        def wait_for(fn, part):
            deadline = time.monotonic() + 7
            while time.monotonic() < deadline:
                text = fn()
                if part in text:
                    return text
                time.sleep(0.04)
            self.fail(f"Missing {part!r} in {text!r}")

        tmux("new-session", "-d", "-s", name, "-x", "120", "-y", "45", "--", "/bin/cat", "-u")
        try:
            target = tmux("display-message", "-p", "#{pane_id}")
            session = tmux("display-message", "-p", "#{socket_path},#{pid},0")
            with patch.dict(
                os.environ, {"TMUX": session, "TMUX_PANE": target, "TERM": "xterm-256color"}
            ):
                agent = SimpleNamespace(
                    options=SimpleNamespace(teammate_mode="tmux"), emit=lambda _: None
                )
                with contextlib.closing(MonitorPane(agent, "reviewer")) as pane:
                    pane.notify(
                        {
                            "type": "assistant",
                            "message": {
                                "content": [
                                    {"type": "text", "text": "日本語の調査"},
                                    {"type": "tool_use", "name": "Glob"},
                                ]
                            },
                        }
                    )
                    panes = wait_for(lambda: tmux("list-panes", "-F", "#{pane_id}"), "\n")
                    other = next(p for p in panes.splitlines() if p != target)
                    visible = wait_for(lambda: tmux("capture-pane", "-pt", other), "Glob")
                    self.assertIn("reviewer", visible)
                for args in (["init"], ["commit", "--allow-empty", "-m", "baseline"]):
                    subprocess.run(
                        [
                            "git",
                            "-c",
                            "core.hooksPath=/dev/null",
                            "-c",
                            "user.name=Unit",
                            "-c",
                            "user.email=test@example.invalid",
                            *args,
                        ],
                        cwd=self.root,
                        capture_output=True,
                        check=True,
                    )
                argv = [
                    "--demo",
                    "--bare",
                    "--cwd",
                    str(self.root),
                    "--home",
                    str(self.home),
                    "--worktree",
                    "demo-branch",
                    "--tmux",
                    "--tools",
                    "",
                    "--",
                    "Test ; literal",
                ]
                opts = parser().parse_intermixed_args(argv)
                with (
                    patch.object(sys.stdin, "isatty", return_value=True),
                    patch.object(sys.stdout, "isatty", return_value=True),
                ):
                    self.assertEqual(launch(self.config, opts, argv), 0)
                # A new window runs the actual Kiso CLI and creates an isolated Git checkout.
                visible = wait_for(
                    lambda: tmux("capture-pane", "-pt", name + ":1", check=False), "offline demo"
                )
                self.assertIn("Test ; literal", visible)
                self.assertTrue((self.root / ".kiso/worktrees/demo-branch/.git").exists())
                self.assertFalse(list((self.home / "launch").glob("*.json")))
                tmux("send-keys", "-t", name + ":1", "/exit", "Enter")
                wait_for(lambda: tmux("display-message", "-p", "#{session_windows}"), "1")
        finally:
            tmux("kill-server", check=False)
