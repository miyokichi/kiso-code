"""Optional tmux launch and display-only teammate panes."""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .util import KisoError, clip, dumps, load_json, secure_dir, terminal, uid


def launch(config, ns, argv):
    if ns.worktree is None or ns.print_mode or ns.background or ns.input_format != "text":
        raise KisoError("Use --tmux with --worktree in interactive mode")
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise KisoError("tmux requires an interactive terminal")
    if not shutil.which("tmux"):
        raise KisoError("Install tmux 3.2 or newer to use --tmux")
    # tmux parses its own command separators. User text stays out of that
    # grammar, including prompts containing semicolons and leading options.
    args = list(argv)
    boundary = args.index("--") if "--" in args else len(args)
    args = [v for i, v in enumerate(args) if i >= boundary or v not in ("--tmux", "--tmux=classic")]
    name = "kiso-" + uid()[:8]
    source = Path(__file__).resolve().parent.parent
    code = (
        "import sys;sys.path.insert(0,sys.argv[1]);from kiso.multiplex import enter;"
        "raise SystemExit(enter(sys.argv[2]))"
    )
    folder = secure_dir(config.home / "launch")
    fd, path = tempfile.mkstemp(dir=folder, prefix=name + "-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fp:
            fp.write(dumps({"argv": args}))
        if os.getenv("TMUX"):
            command = ["tmux", "new-window", "-n", name, "-c", os.getcwd()]
        else:
            command = [
                "tmux",
                "-L",
                name,
                "-f",
                os.devnull,
                "new-session",
                "-s",
                name,
                "-c",
                os.getcwd(),
            ]
            print(f"Reattach with tmux -L {name} attach-session -t {name}", flush=True)
        rc = subprocess.call(
            [*command, "--", sys.executable, "-I", "-S", "-c", code, str(source), path]
        )
        if rc:
            raise KisoError(f"tmux exited with status {rc}")
        return 0
    except BaseException:
        Path(path).unlink(missing_ok=True)
        raise


def enter(path):
    from .cli import main

    try:
        opts = load_json(path)
    finally:
        Path(path).unlink(missing_ok=True)
    return main(opts["argv"])


class MonitorPane:
    """Pipe sanitized text to a sink pane. No shell receives model output."""

    def __init__(self, agent, name):
        self.process = None
        mode = agent.options.teammate_mode
        if mode == "in-process":
            return
        target = os.environ.get("TMUX_PANE", "")
        if (
            not os.environ.get("TMUX")
            or not re.fullmatch(r"%\d+", target)
            or not shutil.which("tmux")
        ):
            if mode == "tmux":
                agent.emit(
                    {
                        "type": "system",
                        "subtype": "warning",
                        "message": "No active tmux pane. Displaying the teammate in-process.",
                    }
                )
            return
        try:
            self.process = subprocess.Popen(
                ["tmux", "split-window", "-d", "-I", "-t", target],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self.write("Kiso  ·  " + name + "\n")
        except OSError as exc:
            agent.emit({"type": "system", "subtype": "warning", "message": str(exc)})

    def write(self, text):
        if self.process is None:
            return
        with contextlib.suppress(OSError, ValueError):
            self.process.stdin.write(terminal(clip(text, 4000)).replace("\n", "\r\n").encode())
            self.process.stdin.flush()

    def notify(self, event):
        if event["type"] == "assistant":
            for block in event["message"]["content"]:
                if block["type"] == "text":
                    self.write(block["text"] + "\n")
                elif block["type"] == "tool_use":
                    self.write("→ " + block["name"] + "\n")
        elif event["type"] == "tool_progress" and event.get("status") == "error":
            self.write("Error · " + event["tool_name"] + "\n")

    def close(self):
        proc = self.process
        if proc is None:
            return
        with contextlib.suppress(OSError):
            proc.stdin.close()
        try:
            proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            proc.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=1)
        self.process = None
