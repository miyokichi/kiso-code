"""Double-click launcher for desktops with Python 3.11+ installed."""

import os
import sys
from pathlib import Path


def start():
    os.chdir(Path(__file__).resolve().parent)
    if sys.version_info < (3, 11):  # noqa: UP036 - a double click may use older system Python
        return "Python 3.11 以降をインストールしてください。"
    from kiso.cli import main

    if main(["--desktop"]):
        return "Kiso を起動できません。ブラウザと .env の設定を確認してください。"
    return None


if __name__ == "__main__":
    error = start()
    if error and sys.platform == "win32" and sys.stderr is None:
        import ctypes

        ctypes.windll.user32.MessageBoxW(0, error, "Kiso Code", 0x10)
    raise SystemExit(error)
