from __future__ import annotations
import os, sys
from pathlib import Path

def _prepare_vlc_runtime() -> None:
    if sys.platform != "win32": return
    base = Path(sys.executable).resolve().parent
    for folder in (base / "vlc", base, Path(getattr(sys, "_MEIPASS", base)) / "vlc"):
        if (folder / "libvlc.dll").exists():
            os.add_dll_directory(str(folder))
            os.environ["VLC_PLUGIN_PATH"] = str(folder / "plugins")
            break

def main() -> int:
    _prepare_vlc_runtime()
    from PySide6.QtWidgets import QApplication
    from .ui.main_window import MainWindow
    app = QApplication(sys.argv)
    app.setApplicationName("KRAI PLAYER")
    app.setOrganizationName("KRAI")
    window = MainWindow()
    window.show()
    return app.exec()
