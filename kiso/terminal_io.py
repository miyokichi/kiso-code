"""Input from explicitly requested local clipboard and text-editor operations."""

from __future__ import annotations

import base64
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .files import MAX_MEDIA, _mime
from .jobs import child_env, run_process
from .line_editor import MAX_DRAFT
from .types import Media
from .util import KisoError


def _clipboard_commands():
    if sys.platform == "darwin":
        yield [
            "osascript",
            "-l",
            "JavaScript",
            "-e",
            """ObjC.import('AppKit')
const data = $.NSPasteboard.generalPasteboard.dataForType($.NSPasteboardTypePNG)
if (data.isNil()) throw Error('No PNG on clipboard')
$.NSFileHandle.fileHandleWithStandardOutput.writeData(data)""",
        ]
        return
    if os.name == "nt" or "WSL_DISTRO_NAME" in os.environ:
        yield [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-STA",
            "-Command",
            """Add-Type -AssemblyName System.Windows.Forms
$img = [System.Windows.Forms.Clipboard]::GetImage()
if (!$img) {exit 1}
$buf = New-Object System.IO.MemoryStream
$img.Save($buf,[System.Drawing.Imaging.ImageFormat]::Png)
$buf.WriteTo([Console]::OpenStandardOutput())""",
        ]
    if os.getenv("WAYLAND_DISPLAY"):
        yield ["wl-paste", "--no-newline", "--type", "image/png"]
    if os.getenv("DISPLAY"):
        yield ["xclip", "-selection", "clipboard", "-t", "image/png", "-o"]


def clipboard_image(config, attached):
    """Only read on a local keypress. Never paste clipboard text as commands."""
    if len(attached) >= 4:
        raise KisoError("画像は一度に 4 枚までです。")
    remaining = MAX_MEDIA - sum(len(item.data) // 4 * 3 - item.data.count("=") for item in attached)
    env = child_env(config)
    found = False
    for cmd in _clipboard_commands():
        exe = shutil.which(cmd[0])
        if not exe:
            continue
        found = True
        code, data = run_process(
            [exe, *cmd[1:]],
            env=env,
            cwd=tempfile.gettempdir(),
            timeout=3,
            limit=remaining,
            stderr=subprocess.DEVNULL,
            binary=True,
        )
        mime = _mime(data)
        if not code and len(data) >= 12 and mime and mime.startswith("image/"):
            return Media(mime, base64.b64encode(data).decode("ascii"))
    if found:
        raise KisoError(
            "クリップボードから画像を取得できませんでした。コピーした画像を確認してください。"
        )
    raise KisoError("画像の貼り付けに使えるコマンドがありません。@画像ファイル でも添付できます。")


def edit_draft(config, text):
    """Run a user-selected editor directly, with a private draft outside the project."""
    command = os.getenv("VISUAL") or os.getenv("EDITOR") or ""
    argv = shlex.split(command)
    if not argv:
        raise KisoError("環境変数 VISUAL または EDITOR にエディタを指定してください。")
    executable = shutil.which(os.path.expanduser(argv[0]))
    if not executable:
        raise KisoError("指定されたエディタを起動できません。")
    with tempfile.TemporaryDirectory(prefix="kiso-draft-") as directory:
        path = Path(directory) / "prompt.md"
        path.touch(mode=0o600)
        path.write_text(text, encoding="utf-8")
        result = subprocess.run(
            [str(Path(executable).absolute()), *argv[1:], str(path)],
            cwd=directory,
            env=child_env(config),
            check=False,
        )
        if result.returncode != 0:
            raise KisoError("エディタが異常終了したため下書きを変更しませんでした。")
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_DRAFT * 4:
            raise KisoError("下書きのファイルを読み取れません。")
        with path.open(encoding="utf-8") as fp:
            data = fp.read(MAX_DRAFT + 1)
        if len(data) > MAX_DRAFT:
            raise KisoError(f"下書きは {MAX_DRAFT} 文字までです。")
        return data.removesuffix("\n")
