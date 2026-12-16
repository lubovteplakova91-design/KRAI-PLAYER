"""KRAI PLAYER — initial Windows desktop application shell.

The VLC integration is deliberately isolated behind an optional dependency.
Native video/fullscreen lifecycle work will be added only with Windows runtime
verification; this first slice establishes a runnable Qt application.
"""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

try:
    import vlc  # type: ignore[import-not-found]
except ImportError:
    vlc = None


class KraiPlayer(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("KRAI PLAYER")
        self.resize(1100, 680)
        self.setMinimumSize(760, 480)
        self._instance = vlc.Instance() if vlc is not None else None
        self._player = self._instance.media_player_new() if self._instance else None
        self._current_file: Path | None = None

        root = QWidget(self)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(16)

        self.brand = QLabel("KRAI PLAYER")
        self.brand.setObjectName("brand")
        self.brand.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.status = QLabel("Your media. Your space.")
        self.status.setObjectName("status")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.video_surface = QWidget()
        self.video_surface.setObjectName("videoSurface")
        self.video_surface.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self.video_surface.setMinimumHeight(300)

        self.open_button = QPushButton("Open media")
        self.open_button.clicked.connect(self.open_media)
        self.play_button = QPushButton("Play")
        self.play_button.clicked.connect(self.play)
        self.pause_button = QPushButton("Pause")
        self.pause_button.clicked.connect(self.pause)
        self.stop_button = QPushButton("Stop")
        self.stop_button.clicked.connect(self.stop)

        controls = QWidget()
        from PySide6.QtWidgets import QHBoxLayout
        control_layout = QHBoxLayout(controls)
        control_layout.setContentsMargins(0, 0, 0, 0)
        for button in (self.open_button, self.play_button, self.pause_button, self.stop_button):
            control_layout.addWidget(button)

        layout.addWidget(self.brand)
        layout.addWidget(self.status)
        layout.addWidget(self.video_surface, 1)
        layout.addWidget(controls)
        self.setCentralWidget(root)
        self.setStyleSheet("""
            QMainWindow, QWidget { background: #101216; color: #eef1f5; }
            QLabel#brand { color: #f4f6f8; font-size: 30px; font-weight: 650; letter-spacing: 5px; }
            QLabel#status { color: #9da6b2; font-size: 13px; }
            QWidget#videoSurface { background: #080a0d; border: 1px solid #343a44; border-radius: 12px; }
            QPushButton { background: #252b34; color: #f2f4f7; border: 1px solid #414956;
                          border-radius: 9px; padding: 11px 20px; }
            QPushButton:hover { background: #343c48; }
            QPushButton:pressed { background: #171b21; }
        """)

        if self._player is None:
            self.status.setText("VLC runtime not found — install VLC to enable playback.")

    def open_media(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self, "Open media", "", "Media files (*.*)"
        )
        if not filename:
            return
        self._current_file = Path(filename)
        self.status.setText(self._current_file.name)
        if self._player is None or self._instance is None:
            QMessageBox.information(
                self, "Playback unavailable",
                "The VLC runtime is not available. Install 64-bit VLC to play media."
            )
            return
        media = self._instance.media_new(str(self._current_file))
        self._player.set_media(media)
        if self._current_file.suffix.lower() not in {".mp3", ".flac", ".wav", ".aac", ".ogg", ".m4a"}:
            if sys.platform == "win32":
                self._player.set_hwnd(int(self.video_surface.winId()))
            elif sys.platform == "darwin":
                self._player.set_nsobject(int(self.video_surface.winId()))
            else:
                self._player.set_xwindow(int(self.video_surface.winId()))

    def play(self) -> None:
        if self._player is not None and self._current_file is not None:
            self._player.play()

    def pause(self) -> None:
        if self._player is not None:
            self._player.pause()

    def stop(self) -> None:
        if self._player is not None:
            self._player.stop()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API name
        if self._player is not None:
            self._player.stop()
            self._player.set_media(None)
            self._player.release()
        if self._instance is not None:
            self._instance.release()
        event.accept()


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("KRAI PLAYER")
    window = KraiPlayer()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
