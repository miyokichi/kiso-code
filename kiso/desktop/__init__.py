"""Optional native UI. Importing this package never imports Qt."""

from __future__ import annotations

import os
import sys
from importlib.util import find_spec

from ..util import KisoError

INSTALL = "デスクトップ版には PySide6 が必要です。プロジェクトで uv sync --extra desktop を実行してください。"


def installed():
    return find_spec("PySide6") is not None


def launch(ns):
    if not installed():
        raise KisoError(INSTALL)
    if sys.platform.startswith("linux") and not (
        os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY") or os.getenv("QT_QPA_PLATFORM")
    ):
        raise KisoError("画面を利用できません。デスクトップ環境で起動してください。")
    try:
        from .window import run
    except (ImportError, OSError) as exc:
        raise KisoError(
            "Qt WebEngine を読み込めません。PySide6 と OS の GUI ライブラリを確認してください。"
            " ブラウザ版は kiso --web で起動できます。"
        ) from exc
    return run(ns)


def main():
    """GUI-script entry point. Never pass Kiso arguments through Qt's CLI parser."""
    from ..cli import main as cli

    if not installed():
        if sys.platform == "win32" and sys.stderr is None:
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, INSTALL, "Kiso Code", 0x10)
        elif sys.stderr:
            print(INSTALL, file=sys.stderr)
        return 2
    return cli(["--desktop", *sys.argv[1:]])
