import os
import sys
import sqlite3
from pathlib import Path
from PySide6.QtCore import Qt, QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
import json
from PySide6.QtWidgets import QApplication
from krai_player.core.database import get_app_data_dir
from krai_player.ui.widgets import KraiSplashScreen


def _read_saved_scale() -> str:
    try:
        db_path = get_app_data_dir() / "krai_library.db"
        if db_path.exists():
            conn = sqlite3.connect(str(db_path))
            row = conn.execute("SELECT value FROM settings WHERE key = 'ui_scale'").fetchone()
            conn.close()
            if row:
                return str(row[0])
    except Exception:
        pass
    return "1.0"


def _resolve_logo_path() -> str:
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        p = base / "assets" / "krai_logo.png"
        if p.exists():
            return str(p)
    return str(Path(__file__).resolve().parent / "assets" / "krai_logo.png")


def _dispatch_forwarded_files(client, window):
    try:
        payload = bytes(client.readAll()).decode("utf-8").strip()
        data = json.loads(payload) if payload else {}
        paths = data.get("paths", [])
        if isinstance(paths, list) and paths:
            QTimer.singleShot(0, lambda p=paths: window.open_external_paths(p))
    except Exception:
        pass


def _forward_to_running_instance(paths: list[str]) -> bool:
    socket = QLocalSocket()
    socket.connectToServer("KRAI_PLAYER_SINGLE_INSTANCE")
    if not socket.waitForConnected(150):
        return False
    payload = json.dumps({"paths": paths}, ensure_ascii=False).encode("utf-8") + b"\n"
    socket.write(payload)
    socket.flush()
    delivered = socket.waitForBytesWritten(400)
    socket.disconnectFromServer()
    return delivered


def main():
    args = list(sys.argv[1:])
    smoke_test = "--smoke-test" in args
    force_new_instance = "--new-instance" in args or smoke_test
    args = [arg for arg in args if arg not in ("--new-instance", "--smoke-test")]
    initial_files = [arg for arg in args if os.path.exists(arg)]
    if not force_new_instance and _forward_to_running_instance(initial_files):
        return

    scale = _read_saved_scale()
    if scale != "1.0":
        os.environ["QT_SCALE_FACTOR"] = scale

    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication([sys.argv[0]] if smoke_test else sys.argv)
    app.setApplicationName("KRAI PLAYER")
    app.setOrganizationName("KRAI")

    logo_path = _resolve_logo_path()
    splash = None
    if not smoke_test:
        splash = KraiSplashScreen(logo_path)
        splash.show()
        app.processEvents()

    # Import the heavy UI/media stack only after the splash is visible.
    from krai_player.ui.main_window import KraiMainWindow

    window = KraiMainWindow(logo_path=logo_path, initial_files=initial_files)

    if smoke_test:
        window.show()
        app.processEvents()
        engine = getattr(window, "engine", None)
        engine_ready = engine is not None and getattr(engine, "player", None) is not None

        # Visit every primary section without starting media or making network
        # requests. This exercises the real page-switch/layout initialization
        # path in both the build directory and the installed Windows package.
        page_indices = {
            "video": 0, "music": 1, "online": 2,
            "radio": 3, "iptv": 4, "settings": 5,
        }
        page_checks = []
        for page_key, expected_index in page_indices.items():
            window.switch_page(page_key, restore_playback=False)
            app.processEvents()
            page_checks.append(
                window.pages.currentIndex() == expected_index
                and window.pages.currentWidget() is not None
                and window.pages.currentWidget().isVisible()
            )

        try:
            video_hwnd = int(window.video_surface.winId())
            iptv_hwnd = int(window.iptv_video_surface.winId())
            surfaces_ready = video_hwnd > 0 and iptv_hwnd > 0
        except Exception:
            surfaces_ready = False

        window.close()
        app.processEvents()
        return 0 if engine_ready and all(page_checks) and surfaces_ready else 3

    instance_server = QLocalServer(app)
    if not force_new_instance:
        QLocalServer.removeServer("KRAI_PLAYER_SINGLE_INSTANCE")
        instance_server.listen("KRAI_PLAYER_SINGLE_INSTANCE")

    def receive_forwarded_files():
        while instance_server.hasPendingConnections():
            client = instance_server.nextPendingConnection()
            client.readyRead.connect(lambda c=client: _dispatch_forwarded_files(c, window))
            if client.bytesAvailable():
                _dispatch_forwarded_files(client, window)

    instance_server.newConnection.connect(receive_forwarded_files)

    def finish_startup():
        window.show()
        splash.finish(window)

    finish_startup()
    sys.exit(app.exec())


if __name__ == "__main__":
    sys.exit(main())
