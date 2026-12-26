"""Double-click launcher for desktops with Python 3.11+ installed."""

import os
import sys
from pathlib import Path


def start():
    root = Path(__file__).resolve().parent
    os.chdir(root)
    # Double-clicking a .pyw normally uses the system Python, even after uv sync.
    # Reuse this installation's environment without activating a shell.
    local = root / ".venv"
    if (
        "--local-python" not in sys.argv
        and local.resolve() != Path(sys.prefix).resolve()
        and (local / "pyvenv.cfg").is_file()
    ):
        python = local / ("Scripts/pythonw.exe" if sys.platform == "win32" else "bin/python")
        if python.is_file():
            import subprocess

            return subprocess.call([str(python), str(root / "Kiso.pyw"), "--local-python"])
    if sys.version_info < (3, 11):  # noqa: UP036 - a double click may use older system Python
        return "Python 3.11 以降をインストールしてください。"
    from kiso.cli import main

    if main(["--desktop"]):
        return "Kiso を起動できません。PySide6、ブラウザ、.env の設定を確認してください。"
    return None


if __name__ == "__main__":
    error = start()
    if isinstance(error, str) and sys.platform == "win32" and sys.stderr is None:
        import ctypes

        ctypes.windll.user32.MessageBoxW(0, error, "Kiso Code", 0x10)
    raise SystemExit(error)
