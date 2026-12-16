from __future__ import annotations
import os
from pathlib import Path
import vlc
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QListWidget, QMainWindow, QMessageBox, QPushButton, QSlider, QVBoxLayout, QWidget

class MainWindow(QMainWindow):
    """LibVLC-backed local audio/video player baseline."""
    def __init__(self):
        super().__init__()
        self.setWindowTitle("KRAI PLAYER")
        self.resize(1100, 700)
        self.setMinimumSize(760, 480)
        self._files, self._index, self._seeking = [], -1, False
        self._instance = vlc.Instance("--no-video-title-show", "--quiet")
        self._player = self._instance.media_player_new()
        self._build_ui()
        self._player.audio_set_volume(50)
        self._player.set_hwnd(int(self.video_surface.winId()))
        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._sync_position)
        self._timer.start()

    def _build_ui(self):
        self.setStyleSheet("""
        QMainWindow,QWidget{background:#e8ebef;color:#202832}
        QLabel#brand{font-size:24px;font-weight:700;color:#26313d}
        QWidget#video{background:#15191e;border:1px solid #aeb7c2;border-radius:12px}
        QPushButton{background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #fff,stop:1 #cbd2da);border:1px solid #aab3be;border-radius:18px;padding:9px 16px;font-weight:600}
        QPushButton:hover{border:1px solid #7d8b9b}
        QListWidget{background:#f7f8fa;border:1px solid #c5ccd4;border-radius:10px;padding:6px}
        QSlider::groove:horizontal{height:6px;background:#c3cbd4;border-radius:3px}
        QSlider::handle:horizontal{background:#78899b;width:14px;margin:-5px 0;border-radius:7px}
        """)
        root=QWidget(); outer=QVBoxLayout(root); header=QHBoxLayout()
        brand=QLabel("KRAI PLAYER"); brand.setObjectName("brand"); header.addWidget(brand); header.addStretch(1)
        self.status=QLabel("Premium Silver · Local media"); header.addWidget(self.status); outer.addLayout(header)
        body=QHBoxLayout(); self.video_surface=QWidget(); self.video_surface.setObjectName("video")
        self.video_surface.setAttribute(Qt.WidgetAttribute.WA_NativeWindow,True)
        self.video_surface.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors,True)
        body.addWidget(self.video_surface,4)
        self.playlist=QListWidget(); self.playlist.setMinimumWidth(230)
        self.playlist.itemDoubleClicked.connect(lambda _item:self.play_selected()); body.addWidget(self.playlist,1); outer.addLayout(body,1)
        controls=QHBoxLayout()
        for label,callback in [("Добавить",self.open_files),("⏮",self.previous_track),("▶ / ❚❚",self.toggle_play),("⏭",self.next_track)]:
            b=QPushButton(label); b.clicked.connect(callback); controls.addWidget(b)
        self.position_label=QLabel("00:00 / 00:00"); controls.addWidget(self.position_label)
        self.position=QSlider(Qt.Orientation.Horizontal); self.position.setRange(0,1000)
        self.position.sliderPressed.connect(lambda:setattr(self,"_seeking",True)); self.position.sliderReleased.connect(self._seek); controls.addWidget(self.position,1)
        controls.addWidget(QLabel("Громкость")); self.volume=QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0,100); self.volume.setValue(50); self.volume.setFixedWidth(110)
        self.volume.valueChanged.connect(lambda value:self._player.audio_set_volume(value)); controls.addWidget(self.volume)
        outer.addLayout(controls); self.setCentralWidget(root)

    def open_files(self):
        paths,_=QFileDialog.getOpenFileNames(self,"Открыть медиафайлы",str(Path.home()),
        "Медиафайлы (*.mp3 *.flac *.wav *.m4a *.aac *.ogg *.opus *.mp4 *.mkv *.avi *.mov *.wmv *.webm);;Все файлы (*.*)")
        if not paths:return
        first=len(self._files)
        for p in paths:
            if p not in self._files:self._files.append(p); self.playlist.addItem(Path(p).name)
        if self._index<0:self._play_index(first)

    def play_selected(self):
        row=self.playlist.currentRow()
        if row>=0:self._play_index(row)

    def _play_index(self,index):
        if not 0<=index<len(self._files):return
        self._index=index; media=self._instance.media_new_path(os.path.abspath(self._files[index]))
        self._player.set_media(media); self._player.set_hwnd(int(self.video_surface.winId()))
        self._player.audio_set_volume(self.volume.value()); result=self._player.play()
        self.playlist.setCurrentRow(index); self.status.setText(Path(self._files[index]).name)
        if result==-1:QMessageBox.warning(self,"KRAI PLAYER","LibVLC не смог начать воспроизведение этого файла.")

    def toggle_play(self):
        if self._index<0:
            if self._files:self._play_index(0)
            else:self.open_files()
        elif self._player.is_playing():self._player.pause()
        else:self._player.play()

    def next_track(self):
        if self._files:self._play_index((self._index+1)%len(self._files))
    def previous_track(self):
        if self._files:self._play_index((self._index-1)%len(self._files))
    def _sync_position(self):
        if self._seeking:return
        length=self._player.get_length(); current=self._player.get_time()
        if length>0:self.position.setValue(max(0,min(1000,int(current*1000/length))))
        self.position_label.setText(f"{self._fmt(current)} / {self._fmt(length)}")
        if self._player.get_state()==vlc.State.Ended and self._files:self.next_track()
    def _seek(self):
        self._player.set_position(self.position.value()/1000.0); self._seeking=False
    @staticmethod
    def _fmt(ms):
        s=max(0,ms//1000); return f"{s//60:02d}:{s%60:02d}"
    def keyPressEvent(self,event):
        if event.key()==Qt.Key.Key_Space and not event.modifiers():self.toggle_play(); event.accept(); return
        if event.key()==Qt.Key.Key_F11:
            self.showNormal() if self.isFullScreen() else self.showFullScreen(); event.accept(); return
        super().keyPressEvent(event)
    def closeEvent(self,event):
        self._timer.stop(); self._player.stop(); self._player.release(); self._instance.release(); super().closeEvent(event)
