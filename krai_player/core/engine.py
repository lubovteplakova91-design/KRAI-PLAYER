import os
import sys
import ctypes
import logging
import json
import math
import time
from pathlib import Path
from urllib.parse import urlparse
from PySide6.QtCore import QObject, Signal, QTimer, Qt
from .audio_visualizer import AudioSpectrumWorker
from .constants import DEFAULT_VOLUME
from .iptv import ALLOWED_STREAM_SCHEMES

logger = logging.getLogger(__name__)


def _is_remote_media_url(value: str) -> bool:
    """Return true for an allowed network VLC stream URL, never a local path."""
    parsed = urlparse(str(value or ""))
    return parsed.scheme.casefold() in ALLOWED_STREAM_SCHEMES and bool(parsed.netloc)


def _normalize_media_path(file_path: str) -> str:
    """Normalize local filesystem paths without corrupting remote media URLs."""
    value = str(file_path or "")
    if _is_remote_media_url(value):
        return value
    return os.path.normpath(value)


def _is_valid_window_handle(handle: int) -> bool:
    """Use the Windows API to reject stale HWNDs before binding LibVLC."""
    if not sys.platform.startswith("win"):
        return True
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        is_window = user32.IsWindow
        is_window.argtypes = [ctypes.c_void_p]
        is_window.restype = ctypes.c_int
        return bool(is_window(ctypes.c_void_p(int(handle))))
    except (AttributeError, OSError, TypeError, ValueError):
        logger.exception("Could not validate LibVLC HWND %#x with IsWindow", int(handle))
        return False


_VLC_DLL_DIRECTORY_HANDLES: dict[str, object] = {}


def setup_vlc_environment() -> str | None:
    """Locate bundled LibVLC runtime and keep its Windows DLL search handle alive."""
    candidates = []
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        exe_dir = Path(sys.executable).parent
        candidates.extend([exe_dir / "vlc", base / "vlc", exe_dir, base])
    else:
        root = Path(__file__).resolve().parents[2]
        candidates.extend([
            root / "vlc_runtime",
            root / "vlc",
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "VideoLAN" / "VLC",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "VideoLAN" / "VLC",
        ])

    for cand in candidates:
        libvlc = cand / "libvlc.dll"
        if libvlc.is_file():
            os.environ["PYTHON_VLC_MODULE_PATH"] = str(cand)
            os.environ["PYTHON_VLC_LIB_PATH"] = str(libvlc)
            os.environ["VLC_PLUGIN_PATH"] = str(cand / "plugins")
            if hasattr(os, "add_dll_directory"):
                directory_key = str(cand.resolve())
                if directory_key not in _VLC_DLL_DIRECTORY_HANDLES:
                    try:
                        # Keep the returned handle alive for as long as LibVLC may
                        # load dependent DLLs; dropping it unregisters the directory.
                        _VLC_DLL_DIRECTORY_HANDLES[directory_key] = os.add_dll_directory(directory_key)
                    except Exception:
                        logger.exception("Could not register LibVLC DLL directory: %s", directory_key)
            os.environ["PATH"] = str(cand) + os.pathsep + os.environ.get("PATH", "")
            return str(cand)
    return None


EQ_FREQUENCIES = [60, 170, 310, 600, 1000, 3000, 6000, 12000, 14000, 16000]

EQ_PRESETS: dict[str, tuple[float, list[float]]] = {
    "Flat": (0.0, [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]),
    "Bass": (2.0, [8.5, 7.0, 4.5, 1.5, 0.0, -1.0, -1.5, 0.0, 1.0, 1.5]),
    "Rock": (1.5, [5.5, 4.0, -1.5, -3.0, -1.0, 2.5, 5.0, 6.5, 7.0, 7.0]),
    "Pop": (1.0, [-1.5, 2.5, 4.5, 5.0, 3.0, -1.0, -2.0, -1.5, 1.5, 2.5]),
    "Jazz": (1.5, [4.0, 3.0, 1.5, 2.0, -1.5, -1.5, 0.0, 2.0, 3.5, 4.0]),
    "Classical": (1.0, [5.0, 4.0, 3.0, 2.0, -1.5, -1.5, 0.0, 2.5, 4.0, 5.0]),
    "Electronic": (2.0, [6.5, 5.5, 1.5, 0.0, -2.0, 2.0, 1.5, 4.5, 6.0, 6.5]),
    "Hip-Hop": (1.5, [7.0, 6.0, 3.5, 1.0, -1.0, 1.0, 2.0, 3.0, 4.0, 4.0]),
    "R&B": (1.0, [4.5, 3.0, 1.5, 2.0, 3.0, 2.5, 1.5, 2.0, 3.0, 3.5]),
    "Vocal": (0.0, [-3.0, -2.0, 0.0, 2.0, 4.0, 4.5, 3.5, 2.0, 1.0, 0.0]),
    "Dance": (2.0, [6.0, 5.0, 2.0, 0.0, -2.0, 1.0, 3.0, 4.0, 5.0, 5.0]),
    "Reggae": (1.0, [5.0, 3.0, 1.0, -1.0, -2.0, 0.0, 2.0, 3.0, 3.0, 2.0]),
    "Podcast": (0.0, [-6.0, -4.0, -1.0, 3.0, 5.0, 4.0, 2.0, 0.0, -1.0, -2.0]),
}


class KraiPlaybackEngine(QObject):
    state_changed = Signal(str)          # playing, paused, stopped, ended
    media_ended = Signal(str)             # ended media path from LibVLC EndReached event
    position_changed = Signal(int, int)  # current_ms, duration_ms
    media_loaded = Signal(dict)          # metadata / track info
    tracks_updated = Signal(list, list)  # audio_tracks [(id, name)], sub_tracks [(id, name)]
    error_occurred = Signal(str)
    crossfade_cancelled = Signal()
    spectrum_updated = Signal(list)      # 32 visualizer bars [0.0..1.0]
    metadata_changed = Signal(dict)      # ICY/LibVLC stream metadata (radio now-playing)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.vlc_dir = setup_vlc_environment()
        self.vlc = None
        self.instance = None
        self.player = None
        self.equalizer = None
        self.current_path: str = ""
        self.current_media_info: dict = {}
        self.video_widget_id: int | None = None
        self._pending_seek_ms: int = 0
        self._pending_start_paused: bool = False
        self._last_state: str = "stopped"
        self._opening_started_at: float = 0.0
        self._opening_timeout_seconds: float = 20.0
        self._eq_preamp: float = 0.0
        self._eq_bands: list[float] = [0.0] * 10
        self._spectrum_worker: AudioSpectrumWorker | None = None
        self._spectrum_error_reported = False
        self._spectrum_wanted = False
        self._spectrum_restart_requested = False
        self._spectrum_shutdown_requested = False
        self._volume = DEFAULT_VOLUME
        self._muted = False
        self._crossfade_player = None
        self._crossfade_target_path = ""
        self._crossfade_target_info = {}
        self._crossfade_resume_ms = 0
        self._crossfade_duration_ms = 0
        self._crossfade_elapsed_ms = 0.0
        self._crossfade_wait_elapsed_ms = 0.0
        self._crossfade_started_playing = False
        self._crossfade_started_at = 0.0
        self._crossfade_last_tick_at = 0.0
        self._crossfade_audio_ready = False
        self._crossfade_muted = False
        self._crossfade_profile = "standard"
        self._crossfade_last_progress = 0.0
        self._crossfade_last_old_volume = None
        self._crossfade_last_new_volume = None
        self._crossfade_completion_started_at = 0.0
        self._event_manager = None
        self._last_stream_metadata: dict = {}
        self._last_metadata_poll_at = 0.0
        self._last_media_position_ms = 0
        self._last_media_duration_ms = 0
        self._position_clock_base_ms = 0
        self._position_clock_started_at = time.monotonic()
        self._crossfade_timer = QTimer(self)
        self._crossfade_timer.setInterval(20)
        self._crossfade_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._crossfade_timer.timeout.connect(self._tick_crossfade)

        self._init_vlc()

        self.poll_timer = QTimer(self)
        self.poll_timer.setInterval(80)
        self.poll_timer.timeout.connect(self._on_poll)
        self.poll_timer.start()

    def _init_vlc(self):
        try:
            import vlc
            self.vlc = vlc
            args = [
                "--no-video-title-show",
                "--quiet",
                "--avcodec-hw=any",
                "--sub-autodetect-file",
                "--sub-autodetect-fuzzy=3",
                "--freetype-rel-fontsize=18",
                "--freetype-color=16777215",
                "--freetype-outline-thickness=2",
            ]
            self.instance = vlc.Instance(args)
            self.player = self.instance.media_player_new()
            self.player.audio_set_mute(self._muted)
            self._attach_end_event()
            # The video surface is embedded in Qt. Let Qt receive mouse and
            # keyboard events so double-click, right-click menus and shortcuts
            # work instead of being consumed by LibVLC's native video input.
            self.player.video_set_mouse_input(False)
            self.player.video_set_key_input(False)
            self.equalizer = vlc.libvlc_audio_equalizer_new()
            self._apply_equalizer()
        except Exception as exc:
            self.error_occurred.emit(
                f"Ошибка инициализации мультимедийного движка LibVLC: {exc}. "
                "Убедитесь, что библиотеки VLC находятся в папке приложения."
            )

    def _attach_end_event(self):
        """Attach the natural-end event to whichever LibVLC player is active."""
        self._event_manager = None
        if self.player is None or self.vlc is None:
            return
        try:
            self._event_manager = self.player.event_manager()
            self._event_manager.event_attach(
                self.vlc.EventType.MediaPlayerEndReached,
                self._on_media_end_reached,
            )
        except Exception:
            self._event_manager = None

    def _on_media_end_reached(self, _event):
        # LibVLC can invoke callbacks outside the Qt GUI thread. Emitting a Qt
        # signal marshals the slot safely to the receiver's thread.
        self.media_ended.emit(self.current_path or "")

    def set_video_output(self, win_id: int, force: bool = False) -> bool:
        """Bind LibVLC to a native window and retain only a confirmed handle.

        force reapplies the same HWND to LibVLC after a media item is replaced.
        The numeric handle can remain valid while LibVLC's per-media video
        output instance has been torn down and recreated.
        """
        try:
            target = int(win_id)
        except (TypeError, ValueError, OverflowError):
            return False
        if target <= 0 or self.player is None:
            return False
        if not _is_valid_window_handle(target):
            logger.warning("Rejected invalid or stale LibVLC HWND: %#x", target)
            return False

        previous = self.video_widget_id
        if previous == target and not force:
            logger.debug(
                "LibVLC video HWND unchanged: hwnd=%#x state=%s",
                target, self._last_state,
            )
            return True

        logger.info(
            "LibVLC video HWND bind requested: old=%s new=%#x force=%s "
            "state=%s current_path=%r",
            (hex(previous) if previous else None), target, bool(force),
            self._last_state, self.current_path,
        )

        def bind(handle: int):
            if sys.platform.startswith("win"):
                self.player.set_hwnd(handle)
            elif sys.platform == "darwin":
                self.player.set_nsobject(handle)
            else:
                self.player.set_xwindow(handle)

        try:
            bind(target)
        except Exception as exc:
            rollback_ok = False
            if previous:
                try:
                    bind(int(previous))
                    rollback_ok = True
                except Exception:
                    rollback_ok = False
            self.video_widget_id = previous if rollback_ok else None
            logger.exception(
                "LibVLC video HWND bind failed: requested=%#x previous=%s rollback=%s",
                target, (hex(previous) if previous else None), rollback_ok,
            )
            detail = (
                " Предыдущая привязка восстановлена."
                if rollback_ok
                else " Восстановить предыдущую привязку не удалось."
            )
            self.error_occurred.emit(
                f"Не удалось привязать видеовывод LibVLC к HWND {target}: {exc}.{detail}"
            )
            return False

        self.video_widget_id = target
        try:
            has_vout = bool(self.player.has_vout())
        except Exception:
            has_vout = None
        logger.info(
            "LibVLC video HWND bound: hwnd=%#x has_vout=%s state=%s",
            target, has_vout, self._last_state,
        )
        return True

    @property
    def crossfade_active(self) -> bool:
        return self._crossfade_player is not None

    def _reset_crossfade_state(self):
        self._crossfade_player = None
        self._crossfade_target_path = ""
        self._crossfade_target_info = {}
        self._crossfade_resume_ms = 0
        self._crossfade_duration_ms = 0
        self._crossfade_elapsed_ms = 0.0
        self._crossfade_wait_elapsed_ms = 0.0
        self._crossfade_started_playing = False
        self._crossfade_started_at = 0.0
        self._crossfade_last_tick_at = 0.0
        self._crossfade_audio_ready = False
        self._crossfade_muted = False
        self._crossfade_profile = "standard"
        self._crossfade_last_progress = 0.0
        self._crossfade_last_old_volume = None
        self._crossfade_last_new_volume = None
        self._crossfade_completion_started_at = 0.0

    def _cancel_crossfade(self):
        self._crossfade_timer.stop()
        incoming = self._crossfade_player
        self._reset_crossfade_state()
        if incoming is not None:
            try:
                incoming.stop()
            except Exception:
                pass
            try:
                incoming.release()
            except Exception:
                pass
        if self.player is not None:
            try:
                self.player.audio_set_volume(self._volume)
            except Exception:
                pass
        if incoming is not None:
            self.crossfade_cancelled.emit()

    def _settle_crossfade_for_new_target(self):
        """Keep whichever stream is currently dominant before a manual skip."""
        incoming = self._crossfade_player
        if incoming is None:
            return

        promote_incoming = False
        try:
            promote_incoming = (
                self._crossfade_audio_ready
                and self._crossfade_last_progress >= 0.5
                and incoming.get_state() == self.vlc.State.Playing
            )
        except Exception:
            promote_incoming = False

        if not promote_incoming:
            self._cancel_crossfade()
            return

        outgoing = self.player
        target_path = self._crossfade_target_path
        target_info = self._crossfade_target_info
        target_muted = self._crossfade_muted
        self._crossfade_timer.stop()
        self.player = incoming
        self.current_path = target_path
        self.current_media_info = target_info
        self._last_media_position_ms = 0
        self._last_media_duration_ms = 0
        self._reset_position_fallback_clock(0)
        self._pending_seek_ms = 0
        self._pending_start_paused = False
        self._reset_crossfade_state()
        try:
            self.player.audio_set_volume(self._volume)
            self.player.audio_set_mute(target_muted)
        except Exception:
            pass
        if outgoing is not None:
            try:
                outgoing.stop()
                outgoing.release()
            except Exception:
                pass
        self._last_state = "playing"
        self._set_audio_spectrum_active(True)
        self.media_loaded.emit(self.current_media_info)
        self.state_changed.emit("playing")

    def crossfade_to(
        self,
        file_path: str,
        media_info: dict | None = None,
        resume_ms: int = 0,
        duration_ms: int = 4000,
        profile: str = "standard",
    ) -> bool:
        """Overlap two audio-only VLC players with a clocked, equal-power fade."""
        if self._crossfade_player is not None:
            self._settle_crossfade_for_new_target()

        parsed_location = urlparse(str(file_path))
        is_remote = _is_remote_media_url(file_path)
        if (
            self.player is None
            or self.instance is None
            or self.vlc is None
            or (not is_remote and not os.path.isfile(file_path))
            or (self.current_media_info or {}).get("media_type") != "audio"
            or (media_info or {}).get("media_type") != "audio"
            or self._last_state != "playing"
            or self.player.get_state() != self.vlc.State.Playing
        ):
            return False

        incoming = None
        desired_mute = self.is_muted()
        volume_ready = False
        try:
            incoming = self.instance.media_player_new()
            incoming.video_set_mouse_input(False)
            incoming.video_set_key_input(False)
            incoming_media = (
                self.instance.media_new_location(str(file_path))
                if is_remote
                else self.instance.media_new(os.path.normpath(file_path))
            )
            incoming.set_media(incoming_media)
            if self.equalizer is not None:
                incoming.set_equalizer(self.equalizer)

            # Arm mute before starting. Some VLC audio outputs do not exist until
            # playback opens, so volume=0 is retried as soon as the stream is ready.
            try:
                incoming.audio_set_mute(True)
            except Exception:
                pass
            try:
                volume_ready = incoming.audio_set_volume(0) == 0
            except Exception:
                volume_ready = False

            result = incoming.play()
            if result == -1:
                incoming.release()
                return False

            try:
                incoming.audio_set_mute(True)
                # Re-check after play(): opening a new media can replace the
                # audio output, so a pre-play success alone is not sufficient.
                volume_ready = incoming.audio_set_volume(0) == 0
            except Exception:
                volume_ready = False
        except Exception as exc:
            if incoming is not None:
                try:
                    incoming.stop()
                    incoming.release()
                except Exception:
                    pass
            self.error_occurred.emit(f"Не удалось подготовить плавный переход: {exc}")
            return False

        self._crossfade_player = incoming
        self._crossfade_target_path = _normalize_media_path(file_path)
        self._crossfade_target_info = media_info or {
            "file_path": self._crossfade_target_path,
            "title": Path(file_path).stem,
            "media_type": "audio",
        }
        self._crossfade_resume_ms = max(0, int(resume_ms))
        self._crossfade_duration_ms = max(600, int(duration_ms))
        self._crossfade_elapsed_ms = 0.0
        self._crossfade_wait_elapsed_ms = 0.0
        self._crossfade_started_playing = False
        self._crossfade_started_at = 0.0
        self._crossfade_last_tick_at = time.monotonic()
        self._crossfade_audio_ready = volume_ready
        self._crossfade_muted = desired_mute
        self._crossfade_profile = profile if profile in ("soft", "standard", "dj") else "standard"
        self._crossfade_last_progress = 0.0

        # Keep the new stream muted until the fade clock is armed. Unmuting it
        # while its output is still negotiating can create a short burst/pop.
        try:
            incoming.audio_set_mute(True)
            incoming.audio_set_volume(0)
        except Exception:
            pass

        self._crossfade_timer.start()
        return True

    def _apply_crossfade_levels(self, progress: float):
        progress = max(0.0, min(1.0, float(progress)))
        self._crossfade_last_progress = progress

        if self._crossfade_profile == "soft":
            curve = progress * progress * (3.0 - 2.0 * progress)
            old_curve = new_curve = curve
        elif self._crossfade_profile == "dj":
            # Keep both tracks energetic in the middle; bring the incoming track
            # forward a little sooner while the outgoing track recedes more slowly.
            old_curve = progress ** 1.20
            new_curve = progress ** 0.78
        else:
            old_curve = new_curve = progress

        # LibVLC software volume is defined on a 0..100 percent scale.
        # Clamp every gain and normalize the pair so their sum never exceeds the
        # user's master level. This avoids peak overload when both decoded tracks
        # contain loud/transient samples at the same time.
        base_volume = max(0, min(100, int(self._volume)))
        old_gain = math.cos(old_curve * math.pi / 2)
        new_gain = math.sin(new_curve * math.pi / 2)
        gain_sum = old_gain + new_gain
        if gain_sum > 0.0:
            old_gain /= gain_sum
            new_gain /= gain_sum
        old_level = max(0, min(100, int(round(base_volume * old_gain))))
        new_level = max(0, min(100, int(round(base_volume * new_gain))))

        if self.player is not None and old_level != self._crossfade_last_old_volume:
            result = self.player.audio_set_volume(old_level)
            if result == 0:
                self._crossfade_last_old_volume = old_level
        if self._crossfade_player is not None and new_level != self._crossfade_last_new_volume:
            result = self._crossfade_player.audio_set_volume(new_level)
            if result == 0:
                self._crossfade_last_new_volume = new_level

    def _tick_crossfade(self):
        incoming = self._crossfade_player
        if incoming is None or self.vlc is None:
            self._crossfade_timer.stop()
            return

        now = time.monotonic()
        last_tick = self._crossfade_last_tick_at or now
        delta_ms = max(0.0, (now - last_tick) * 1000.0)
        self._crossfade_last_tick_at = now

        try:
            incoming_state = incoming.get_state()
            failed_path = self._crossfade_target_path

            if incoming_state == self.vlc.State.Error:
                self._cancel_crossfade()
                self.error_occurred.emit(
                    f"Не удалось воспроизвести следующий трек: {os.path.basename(failed_path)}"
                )
                return

            if incoming_state == self.vlc.State.Ended:
                self._cancel_crossfade()
                self.error_occurred.emit(
                    f"Следующий трек завершился до окончания плавного перехода: "
                    f"{os.path.basename(failed_path)}"
                )
                return

            if self._last_state == "paused" or incoming_state == self.vlc.State.Paused:
                return

            if incoming_state != self.vlc.State.Playing:
                self._crossfade_wait_elapsed_ms += delta_ms
                if self._crossfade_wait_elapsed_ms >= 15000:
                    self._cancel_crossfade()
                    self.error_occurred.emit(
                        f"Следующий трек не начал воспроизведение за 15 секунд: "
                        f"{os.path.basename(failed_path)}"
                    )
                return

            # Do not let the incoming song become audible until VLC confirms that
            # zero software volume can be applied to its live audio output.
            if not self._crossfade_audio_ready:
                try:
                    incoming.audio_set_mute(True)
                    self._crossfade_audio_ready = incoming.audio_set_volume(0) == 0
                except Exception:
                    self._crossfade_audio_ready = False

                if not self._crossfade_audio_ready:
                    self._crossfade_wait_elapsed_ms += delta_ms
                    if self._crossfade_wait_elapsed_ms >= 15000:
                        self._cancel_crossfade()
                        self.error_occurred.emit(
                            f"Не удалось безопасно подготовить громкость следующего трека: "
                            f"{os.path.basename(failed_path)}"
                        )
                    return

            # Resume a manually selected song at its saved position before unmuting.
            if self._crossfade_resume_ms > 0:
                incoming_duration = int(incoming.get_length())
                if incoming_duration <= 0:
                    self._crossfade_wait_elapsed_ms += delta_ms
                    return
                seek_to = min(self._crossfade_resume_ms, max(0, incoming_duration - 2000))
                incoming.set_time(seek_to)
                self._crossfade_resume_ms = 0

            if not self._crossfade_started_playing:
                self._crossfade_started_playing = True
                self._crossfade_wait_elapsed_ms = 0.0
                self._crossfade_started_at = now
                try:
                    current_rate = float(self.player.get_rate())
                    if abs(current_rate - 1.0) > 0.001:
                        incoming.set_rate(current_rate)
                except Exception:
                    pass
                try:
                    # Establish a confirmed zero-volume baseline before exposing
                    # the incoming stream. This avoids an unattenuated first buffer.
                    incoming.audio_set_volume(0)
                    incoming.audio_set_mute(self._crossfade_muted)
                    self._crossfade_last_new_volume = 0
                    self._crossfade_last_old_volume = None
                except Exception:
                    pass

                try:
                    incoming_duration = int(incoming.get_length())
                    if incoming_duration > 0:
                        safety_margin = max(20, min(100, incoming_duration // 10))
                        usable_duration = max(1, incoming_duration - safety_margin)
                        self._crossfade_duration_ms = min(
                            self._crossfade_duration_ms,
                            usable_duration,
                        )
                except Exception:
                    pass

                try:
                    outgoing_duration = int(self.player.get_length()) if self.player else 0
                    outgoing_position = int(self.player.get_time()) if self.player else 0
                    if outgoing_duration > 0:
                        remaining = outgoing_duration - max(0, outgoing_position)
                        # Never collapse the transition to 1-20 ms when VLC took
                        # time to open the next decoder or the old track just ended.
                        if remaining > 0:
                            self._crossfade_duration_ms = min(
                                self._crossfade_duration_ms,
                                max(600, remaining),
                            )
                except Exception:
                    pass

                self._crossfade_elapsed_ms = 0.0
                self._crossfade_last_progress = 0.0
                self._crossfade_last_tick_at = now
                self._apply_crossfade_levels(0.0)
                return

            # Calculate from monotonic wall-clock time, not accumulated timer
            # deltas. GUI scheduling jitter therefore cannot make the volume jump.
            self._crossfade_elapsed_ms = max(
                0.0, (now - self._crossfade_started_at) * 1000.0
            )
            progress = min(
                1.0,
                self._crossfade_elapsed_ms / max(1.0, float(self._crossfade_duration_ms)),
            )
            self._apply_crossfade_levels(progress)
            if progress < 1.0:
                return

            # Give the output thread a short settling window with the outgoing
            # stream at zero and the incoming stream at its final level before teardown.
            if not self._crossfade_completion_started_at:
                self._crossfade_completion_started_at = now
                return
            if now - self._crossfade_completion_started_at < 0.080:
                return

            outgoing = self.player
            self._crossfade_timer.stop()
            self.player = incoming
            self._attach_end_event()
            self.current_path = self._crossfade_target_path
            self.current_media_info = self._crossfade_target_info
            self._last_media_position_ms = 0
            self._last_media_duration_ms = 0
            self._reset_position_fallback_clock(0)
            self._pending_seek_ms = 0
            self._pending_start_paused = False
            self._reset_crossfade_state()
            self.player.audio_set_volume(self._volume)
            try:
                self.player.audio_set_mute(self.is_muted())
            except Exception:
                pass
            if outgoing is not None:
                try:
                    outgoing.stop()
                    outgoing.release()
                except Exception:
                    pass
            self._last_state = "playing"
            self._set_audio_spectrum_active(True)
            self.media_loaded.emit(self.current_media_info)
            self.state_changed.emit("playing")
        except Exception as exc:
            self._cancel_crossfade()
            self.error_occurred.emit(f"Ошибка плавного перехода между треками: {exc}")

    def load_and_play(self, file_path: str, media_info: dict | None = None, resume_ms: int = 0, start_paused: bool = False):
        self._cancel_crossfade()
        if self.player is None or self.instance is None:
            self.error_occurred.emit("Движок воспроизведения не инициализирован.")
            return
        parsed_location = urlparse(str(file_path))
        is_remote = _is_remote_media_url(file_path)
        if not is_remote and not os.path.exists(file_path):
            self.error_occurred.emit(f"Файл не найден: {file_path}")
            return

        self.current_path = str(file_path) if is_remote else os.path.normpath(file_path)
        self.current_media_info = media_info or {"file_path": self.current_path, "title": Path(file_path).stem}
        self._last_stream_metadata = {}
        self._last_metadata_poll_at = 0.0
        self._last_media_position_ms = max(0, int(resume_ms))
        self._last_media_duration_ms = 0
        self._reset_position_fallback_clock(self._last_media_position_ms)
        self._pending_seek_ms = max(0, int(resume_ms))
        self._pending_start_paused = bool(start_paused)
        if self.current_media_info.get("media_type") == "audio":
            self._start_audio_spectrum()
        else:
            self._set_audio_spectrum_active(False)

        # Keep the native host handle, but do not attempt to rebind before
        # replacing the media: LibVLC may still own the previous media's vout.
        target_video_hwnd = (
            int(self.video_widget_id or 0)
            if self.current_media_info.get("media_type") == "video"
            else 0
        )
        media = (
            self.instance.media_new_location(self.current_path)
            if is_remote
            else self.instance.media_new(self.current_path)
        )
        if self.current_media_info.get("provider") == "IPTV":
            try:
                network_cache = int(self.current_media_info.get("network_cache_ms", 1500))
            except (TypeError, ValueError):
                network_cache = 1500
            network_cache = max(500, min(10000, network_cache))
            media.add_option(f":network-caching={network_cache}")
            if parsed_location.scheme.casefold() in ("http", "https"):
                media.add_option(":http-reconnect")
        # Explicitly stop the preceding input before replacing its media. This
        # closes the previous demux/network session instead of relying on the
        # next set_media() call to eventually tear it down.
        try:
            previous_state = self.player.get_state()
            inactive_states = tuple(
                getattr(self.vlc.State, name, None)
                for name in ("NothingSpecial", "Stopped", "Ended", "Error")
            )
            if previous_state not in inactive_states:
                self.player.stop()
        except Exception:
            logger.debug("Could not stop previous LibVLC input before media replacement", exc_info=True)
        self.player.set_media(media)
        if target_video_hwnd:
            # Explicitly reapply even when the HWND value is unchanged. The
            # old media's video-output object can have been destroyed by
            # set_media(); LibVLC must see the current native target for this
            # new episode before playback starts.
            self.set_video_output(target_video_hwnd, force=True)
        self._apply_equalizer()
        # play() returning 0 only means that LibVLC accepted the command.
        # The stream is not Playing until the poller observes State.Playing.
        self._last_state = "opening"
        self._opening_started_at = time.monotonic()
        res = self.player.play()
        if res == -1:
            self._pending_start_paused = False
            self._last_state = "error"
            self.error_occurred.emit(f"Не удалось воспроизвести файл: {os.path.basename(file_path)}")
            self.state_changed.emit("error")
            return

        self.state_changed.emit("opening")
        self.media_loaded.emit(self.current_media_info)

        # Auto-load external subtitle with same base name if exists
        self._autodetect_external_subtitle(self.current_path)

        # Refresh tracks shortly after playback starts
        QTimer.singleShot(450, self._refresh_tracks)
        QTimer.singleShot(1100, self._refresh_tracks)

    def _autodetect_external_subtitle(self, media_path: str):
        parsed_location = urlparse(str(media_path))
        if _is_remote_media_url(media_path):
            return
        p = Path(media_path)
        for ext in (".srt", ".ass", ".ssa", ".sub", ".vtt"):
            sub_file = p.with_suffix(ext)
            if sub_file.is_file():
                try:
                    self.add_subtitle_file(str(sub_file))
                    break
                except Exception:
                    pass

    def toggle_play_pause(self):
        if not self.player:
            return
        active_player = self._crossfade_player or self.player
        state = active_player.get_state()
        if state == self.vlc.State.Playing:
            self._last_media_position_ms = max(0, self.get_position_ms())
            self._reset_position_fallback_clock(self._last_media_position_ms)
            self.player.pause()
            if self._crossfade_player is not None:
                self._crossfade_player.pause()
            self._last_state = "paused"
            self._crossfade_last_tick_at = time.monotonic()
            self._set_audio_spectrum_active(False)
            self.spectrum_updated.emit([0.015] * 32)
            self.state_changed.emit("paused")
        elif state in (self.vlc.State.Paused, self.vlc.State.Stopped, self.vlc.State.Ended):
            if self._crossfade_player is not None:
                try:
                    if self.player.get_state() not in (
                        self.vlc.State.Ended, self.vlc.State.Error, self.vlc.State.Stopped
                    ):
                        self.player.play()
                    self._crossfade_player.play()
                except Exception:
                    pass
                self._last_state = "playing"
                self._crossfade_last_tick_at = time.monotonic()
                self._set_audio_spectrum_active(True)
                self.state_changed.emit("playing")
            elif state == self.vlc.State.Ended and self.current_path:
                self.load_and_play(self.current_path, self.current_media_info, 0)
            else:
                self._reset_position_fallback_clock(self._last_media_position_ms)
                self._pending_start_paused = False
                self._opening_started_at = time.monotonic()
                self.player.play()
                self._last_state = "opening"
                self._set_audio_spectrum_active(False)
                self.state_changed.emit("opening")

        elif state in (
            getattr(self.vlc.State, "Opening", object()),
            getattr(self.vlc.State, "Buffering", object()),
        ) or self._last_state in ("opening", "buffering"):
            # A pause requested during network startup is applied as soon as
            # LibVLC reaches Playing. A second press cancels that pending pause.
            self._pending_start_paused = not self._pending_start_paused
            self.state_changed.emit("opening")
        elif state == getattr(self.vlc.State, "NothingSpecial", object()):
            if (
                self._last_state in ("opening", "buffering")
                and self._opening_started_at
                and time.monotonic() - self._opening_started_at
                >= self._opening_timeout_seconds
            ):
                self._last_state = "error"
                self._pending_start_paused = False
                self._set_audio_spectrum_active(False)
                try:
                    self.player.stop()
                except Exception:
                    logger.debug("Could not stop a timed-out LibVLC input", exc_info=True)
                self.error_occurred.emit(
                    "Поток не перешёл к воспроизведению за "
                    f"{self._opening_timeout_seconds:.0f} секунд. Входной поток остановлен."
                )
                self.state_changed.emit("error")

    def is_playing(self) -> bool:
        """Return true only after LibVLC confirms the Playing state."""
        return bool(self.player and self._last_state == "playing")

    def pause(self):
        if self.player and self._last_state in ("opening", "buffering"):
            self._pending_start_paused = True
            return
        if self.player and (self.player.is_playing() or self._last_state == "playing"):
            self._pending_start_paused = False
            self._last_media_position_ms = max(0, self.get_position_ms())
            self._reset_position_fallback_clock(self._last_media_position_ms)
            self.player.pause()
            if self._crossfade_player is not None:
                self._crossfade_player.pause()
            self._last_state = "paused"
            self._crossfade_last_tick_at = time.monotonic()
            self._set_audio_spectrum_active(False)
            self.spectrum_updated.emit([0.015] * 32)
            self.state_changed.emit("paused")

    def play(self):
        if not self.player:
            return
        if self._last_state in ("opening", "buffering"):
            self._pending_start_paused = False
            return
        if self._crossfade_player is not None:
            self._pending_start_paused = False
            if self.player.get_state() not in (
                self.vlc.State.Ended, self.vlc.State.Error, self.vlc.State.Stopped
            ) and not self.player.is_playing():
                self.player.play()
            if not self._crossfade_player.is_playing():
                self._crossfade_player.play()
            self._last_state = "playing"
            self._crossfade_last_tick_at = time.monotonic()
            self._set_audio_spectrum_active(True)
            self.state_changed.emit("playing")
        elif not self.player.is_playing():
            self._pending_start_paused = False
            self._reset_position_fallback_clock(self._last_media_position_ms)
            self._opening_started_at = time.monotonic()
            self.player.play()
            self._last_state = "opening"
            self._set_audio_spectrum_active(False)
            self.state_changed.emit("opening")

    def stop(self):
        self._cancel_crossfade()
        if self.player:
            self._pending_start_paused = False
            self.player.stop()
            self._last_state = "stopped"
            self._last_media_position_ms = 0
            self._reset_position_fallback_clock(0)
            self._set_audio_spectrum_active(False)
            self.spectrum_updated.emit([0.015] * 32)
            self.state_changed.emit("stopped")
            self.position_changed.emit(0, 0)

    def seek_ms(self, target_ms: int):
        self._cancel_crossfade()
        if not self.player:
            return
        dur = self.get_duration_ms()
        if dur > 0:
            clamped = max(0, min(int(target_ms), dur))
            self.player.set_time(clamped)
            self._last_media_position_ms = clamped
            self._last_media_duration_ms = dur
            self._reset_position_fallback_clock(clamped)
            self.position_changed.emit(clamped, dur)

    def seek_relative_ms(self, delta_ms: int):
        if not self.player:
            return
        cur = max(0, self.player.get_time())
        self.seek_ms(cur + delta_ms)

    def _start_audio_spectrum(self):
        """Start or schedule loopback capture without blocking the GUI thread."""
        if self._spectrum_shutdown_requested:
            return False

        worker = self._spectrum_worker
        if worker is not None:
            try:
                running = worker.isRunning()
                interrupted = worker.isInterruptionRequested() if running else True
            except RuntimeError:
                running = False
                interrupted = False

            if running:
                if interrupted:
                    # Keep the old QThread alive until its finished signal arrives.
                    # The finished handler starts at most one replacement worker.
                    self._spectrum_restart_requested = True
                return not interrupted

            # QThread has exited but its queued finished callback may not have
            # been delivered yet. Let that callback release it and restart.
            self._spectrum_restart_requested = True
            return False

        self._spectrum_restart_requested = False
        worker = AudioSpectrumWorker(self)
        worker.spectrum_ready.connect(self.spectrum_updated.emit)
        worker.capture_error.connect(self._on_spectrum_capture_error)
        worker.finished.connect(self._on_audio_spectrum_worker_finished)
        self._spectrum_worker = worker
        worker.start()
        return True

    def _cleanup_audio_spectrum_worker(self, worker):
        """Release one finished worker and honor a pending restart exactly once."""
        if worker is None or self._spectrum_worker is not worker:
            return

        self._spectrum_worker = None
        try:
            worker.deleteLater()
        except RuntimeError:
            pass

        restart_requested = self._spectrum_restart_requested
        self._spectrum_restart_requested = False
        if (
            restart_requested
            and self._spectrum_wanted
            and not self._spectrum_shutdown_requested
        ):
            self._start_audio_spectrum()

    def _on_audio_spectrum_worker_finished(self):
        self._cleanup_audio_spectrum_worker(self.sender())

    def _stop_audio_spectrum(self, wait: bool = False):
        """Request capture shutdown; never wait in ordinary playback/UI transitions."""
        self._spectrum_restart_requested = False
        worker = self._spectrum_worker
        if worker is None:
            return True
        try:
            if worker.isRunning():
                worker.stop_capture()
                if not wait:
                    return False
                if not worker.wait(2500):
                    self.error_occurred.emit(
                        "WASAPI capture did not stop within 2.5 seconds."
                    )
                    return False
        except RuntimeError:
            if self._spectrum_worker is worker:
                self._spectrum_worker = None
            return True

        self._cleanup_audio_spectrum_worker(worker)
        return True

    def _set_audio_spectrum_active(self, active: bool):
        # WASAPI loopback lifecycle is asynchronous so a driver/recorder shutdown
        # can never stall the Qt event thread during pause or page transitions.
        should_run = bool(
            active
            and self.current_media_info.get("media_type") == "audio"
            and not self.is_muted()
            and not self._spectrum_shutdown_requested
        )
        self._spectrum_wanted = should_run
        if should_run:
            self._start_audio_spectrum()
        else:
            self._stop_audio_spectrum()
            self.spectrum_updated.emit([0.015] * 32)

    def _on_spectrum_capture_error(self, message: str):
        if not self._spectrum_error_reported:
            self._spectrum_error_reported = True
            self.error_occurred.emit(message)

    def set_volume(self, volume: int):
        self._volume = max(0, min(100, int(volume)))
        if self._crossfade_player is not None:
            progress = self._crossfade_elapsed_ms / max(1, self._crossfade_duration_ms)
            self._apply_crossfade_levels(progress)
        elif self.player:
            self.player.audio_set_volume(self._volume)

    def get_volume(self) -> int:
        return self._volume

    def set_mute(self, muted: bool) -> bool:
        """Set mute consistently on active and crossfade players.

        The requested state is retained even before a player is created, and
        applied to a newly-created LibVLC player during initialization.
        """
        muted = bool(muted)
        try:
            if self.player is not None:
                self.player.audio_set_mute(muted)
            if self._crossfade_player is not None:
                self._crossfade_player.audio_set_mute(muted)
            self._muted = muted
            self._crossfade_muted = muted
            if self._last_state == "playing":
                self._set_audio_spectrum_active(not muted)
            return self.player is not None
        except Exception as exc:
            self.error_occurred.emit(f"Не удалось изменить состояние Mute: {exc}")
            return False

    def is_muted(self) -> bool:
        if self.player is not None:
            try:
                state = self.player.audio_get_mute()
                # LibVLC returns -1 when the state is unavailable. In that
                # case use the last successfully requested state, not bool(-1).
                if state in (0, 1, False, True):
                    self._muted = bool(state)
            except Exception as exc:
                self.error_occurred.emit(f"Не удалось прочитать состояние Mute: {exc}")
        return self._muted

    def set_rate(self, rate: float):
        if self.player:
            self.player.set_rate(max(0.25, min(3.0, float(rate))))
        if self._crossfade_player is not None:
            self._crossfade_player.set_rate(max(0.25, min(3.0, float(rate))))

    def get_rate(self) -> float:
        return float(self.player.get_rate()) if self.player else 1.0

    # --- Video presentation controls ---
    def video_next_frame(self) -> bool:
        if not self.player:
            return False
        try:
            if self.player.is_playing():
                self.player.pause()
                self._last_state = "paused"
                self._set_audio_spectrum_active(False)
                self.state_changed.emit("paused")
            return int(self.player.next_frame()) == 0
        except Exception as exc:
            self.error_occurred.emit(f"Frame step failed: {exc}")
            return False

    def video_take_snapshot(self, filepath: str) -> bool:
        if not self.player or not filepath:
            return False
        try:
            return int(self.player.video_take_snapshot(0, str(filepath), 0, 0)) == 0
        except Exception as exc:
            self.error_occurred.emit(f"Video snapshot failed: {exc}")
            return False

    def set_video_aspect_ratio(self, aspect_ratio: str | None) -> bool:
        if not self.player:
            return False
        try:
            result = self.player.video_set_aspect_ratio(aspect_ratio)
            return result in (None, 0)
        except Exception as exc:
            self.error_occurred.emit(f"Aspect ratio change failed: {exc}")
            return False

    def set_video_scale(self, scale: float) -> bool:
        if not self.player:
            return False
        try:
            result = self.player.video_set_scale(max(0.25, min(2.0, float(scale))))
            return result in (None, 0)
        except Exception as exc:
            self.error_occurred.emit(f"Video zoom change failed: {exc}")
            return False

    def set_video_adjustment(self, adjustment: str, value: float) -> bool:
        if not self.player or self.vlc is None:
            return False
        options = {
            "brightness": self.vlc.VideoAdjustOption.Brightness,
            "contrast": self.vlc.VideoAdjustOption.Contrast,
            "saturation": self.vlc.VideoAdjustOption.Saturation,
        }
        option = options.get(str(adjustment).lower())
        if option is None:
            return False
        try:
            self.player.video_set_adjust_int(self.vlc.VideoAdjustOption.Enable, 1)
            result = self.player.video_set_adjust_float(option, float(value))
            return result in (None, 0)
        except Exception as exc:
            self.error_occurred.emit(f"Video adjustment failed: {exc}")
            return False

    # --- Audio & Subtitle Tracks ---
    def _refresh_tracks(self):
        if not self.player:
            return
        audio_list = []
        sub_list = []
        try:
            a_desc = self.player.audio_get_track_description() or []
            for tid, name in a_desc:
                label = name.decode("utf-8", errors="replace") if isinstance(name, bytes) else str(name)
                audio_list.append((tid, label))
        except Exception:
            pass

        try:
            s_desc = self.player.video_get_spu_description() or []
            for tid, name in s_desc:
                label = name.decode("utf-8", errors="replace") if isinstance(name, bytes) else str(name)
                sub_list.append((tid, label))
        except Exception:
            pass

        self.tracks_updated.emit(audio_list, sub_list)

    def get_current_audio_track(self) -> int:
        return self.player.audio_get_track() if self.player else -1

    def set_audio_track(self, track_id: int):
        if self.player:
            self.player.audio_set_track(int(track_id))

    def get_current_subtitle_track(self) -> int:
        return self.player.video_get_spu() if self.player else -1

    def set_subtitle_track(self, track_id: int):
        if self.player:
            self.player.video_set_spu(int(track_id))

    def add_subtitle_file(self, sub_path: str) -> bool:
        if not self.player or not os.path.exists(sub_path):
            return False
        uri = Path(sub_path).resolve().as_uri()
        ok = False
        try:
            ok = bool(self.player.add_slave(self.vlc.MediaSlaveType.subtitle, uri, True))
        except Exception:
            ok = bool(self.player.video_set_subtitle_file(sub_path))
        QTimer.singleShot(250, self._refresh_tracks)
        return ok

    # --- Real 10-band Hardware/DSP Equalizer via LibVLC ---
    def set_equalizer(self, preamp: float, bands: list[float]) -> bool:
        self._eq_preamp = max(-20.0, min(20.0, float(preamp)))
        padded = (list(bands) + [0.0] * 10)[:10]
        self._eq_bands = [max(-20.0, min(20.0, float(b))) for b in padded]
        return self._apply_equalizer()

    def _apply_equalizer(self) -> bool:
        """Apply DSP settings and report failures instead of silently ignoring them."""
        if self.vlc is None or self.player is None or self.equalizer is None:
            return False
        try:
            self.vlc.libvlc_audio_equalizer_set_preamp(self.equalizer, self._eq_preamp)
            for idx, gain in enumerate(self._eq_bands):
                self.vlc.libvlc_audio_equalizer_set_amp_at_index(self.equalizer, gain, idx)
            result = self.player.set_equalizer(self.equalizer)
            if result not in (None, 0):
                raise RuntimeError(f"LibVLC rejected equalizer settings (code {result}).")
            if self._crossfade_player is not None:
                result = self._crossfade_player.set_equalizer(self.equalizer)
                if result not in (None, 0):
                    raise RuntimeError(
                        f"LibVLC rejected equalizer settings for crossfade (code {result})."
                    )
            return True
        except Exception as exc:
            self.error_occurred.emit(f"Не удалось применить эквалайзер LibVLC: {exc}")
            return False

    def _get_media_duration_fallback(self) -> int:
        """Return a known duration when LibVLC has not populated get_length yet."""
        candidates = []
        info_duration = (self.current_media_info or {}).get("duration_ms", 0)
        try:
            candidates.append(int(info_duration or 0))
        except (TypeError, ValueError):
            pass
        try:
            media = self.player.get_media() if self.player else None
            if media is not None:
                candidates.append(int(media.get_duration() or 0))
        except Exception:
            pass
        return max((value for value in candidates if value > 0), default=0)

    def _reset_position_fallback_clock(self, position_ms: int | None = None):
        """Anchor the monotonic fallback clock to a confirmed media position."""
        if position_ms is None:
            position_ms = self._last_media_position_ms
        self._position_clock_base_ms = max(0, int(position_ms or 0))
        self._position_clock_started_at = time.monotonic()

    def _fallback_playback_position_ms(self, duration_ms: int = 0) -> int:
        """Estimate elapsed playback only while VLC reports Playing but no clock."""
        cached = max(0, int(self._last_media_position_ms))
        if self._last_state != "playing":
            return cached

        elapsed_ms = max(
            0, int((time.monotonic() - self._position_clock_started_at) * 1000)
        )
        # Give LibVLC a short startup window before using the wall-clock fallback.
        if elapsed_ms < 900:
            return cached

        estimated = max(cached, self._position_clock_base_ms + elapsed_ms)
        if duration_ms > 0:
            estimated = min(estimated, int(duration_ms))
        return estimated

    def get_position_ms(self) -> int:
        if not self.player:
            return 0
        try:
            current = int(self.player.get_time())
        except Exception:
            current = -1
        if current > 0:
            duration = self.get_duration_ms()
            return min(current, duration) if duration > 0 else current
        if self._last_state == "playing":
            return self._fallback_playback_position_ms(self.get_duration_ms())
        return max(0, int(self._last_media_position_ms))

    def get_duration_ms(self) -> int:
        if not self.player:
            return 0
        try:
            duration = int(self.player.get_length())
        except Exception:
            duration = -1
        if duration > 0:
            return duration
        if self._last_media_duration_ms > 0:
            return int(self._last_media_duration_ms)
        return self._get_media_duration_fallback()

    def _poll_stream_metadata(self):
        """Read current ICY/LibVLC metadata for a live radio stream at most once per second."""
        if (getattr(self, "current_media_info", {}) or {}).get("provider") != "Radio Browser":
            return
        now = time.monotonic()
        if now - float(getattr(self, "_last_metadata_poll_at", 0.0)) < 1.0:
            return
        self._last_metadata_poll_at = now
        try:
            media = self.player.get_media()
            meta_api = getattr(self.vlc, "Meta", None)
        except Exception:
            return
        if media is None or meta_api is None:
            return

        values = {}
        for field, enum_name in (
            ("now_playing", "NowPlaying"),
            ("title", "Title"),
            ("artist", "Artist"),
            ("album", "Album"),
            ("genre", "Genre"),
        ):
            meta_key = getattr(meta_api, enum_name, None)
            if meta_key is None:
                continue
            try:
                value = media.get_meta(meta_key)
            except Exception:
                continue
            value = str(value or "").strip()
            if value:
                values[field] = value

        if not values:
            return
        if not values.get("title") and values.get("now_playing"):
            values["title"] = values["now_playing"]
        if not values.get("now_playing") and values.get("title"):
            values["now_playing"] = values["title"]
        if values != getattr(self, "_last_stream_metadata", {}):
            self._last_stream_metadata = dict(values)
            self.metadata_changed.emit(dict(values))

    def _on_poll(self):
        if not self.player or not self.vlc:
            return

        state = self.player.get_state()
        if state in (
            getattr(self.vlc.State, "Opening", object()),
            getattr(self.vlc.State, "Buffering", object()),
        ):
            logical_state = (
                "buffering"
                if state == getattr(self.vlc.State, "Buffering", None)
                else "opening"
            )
            if self._last_state != logical_state:
                self._last_state = logical_state
                self.state_changed.emit(logical_state)
            if (
                self._opening_started_at
                and time.monotonic() - self._opening_started_at
                >= self._opening_timeout_seconds
            ):
                self._last_state = "error"
                self._pending_start_paused = False
                self._set_audio_spectrum_active(False)
                try:
                    self.player.stop()
                except Exception:
                    logger.debug("Could not stop a timed-out LibVLC input", exc_info=True)
                self.error_occurred.emit(
                    "Поток не перешёл к воспроизведению за "
                    f"{self._opening_timeout_seconds:.0f} секунд. Входной поток остановлен."
                )
                self.state_changed.emit("error")
            return

        if state == self.vlc.State.Playing:
            if (getattr(self, "current_media_info", {}) or {}).get("provider") == "Radio Browser":
                self._poll_stream_metadata()
            try:
                dur = int(self.player.get_length())
            except Exception:
                dur = -1
            if dur <= 0:
                dur = self.get_duration_ms()

            try:
                cur = int(self.player.get_time())
            except Exception:
                cur = -1

            # Some LibVLC builds keep get_time() at zero even while the stream
            # is Playing. Ask for the normalized playback position as a second
            # source before falling back to the monotonic playback clock.
            if cur <= 0 and dur > 0:
                try:
                    ratio = float(self.player.get_position())
                except Exception:
                    ratio = 0.0
                if 0.0 < ratio <= 1.0:
                    cur = int(ratio * dur)

            used_clock_fallback = False
            if cur <= 0:
                fallback_position = self._fallback_playback_position_ms(dur)
                if fallback_position > 0:
                    cur = fallback_position
                    used_clock_fallback = True
                else:
                    cur = max(0, int(self._last_media_position_ms))

            if self._pending_seek_ms > 0 and dur > 0:
                seek_to = min(self._pending_seek_ms, max(0, dur - 2000))
                self._pending_seek_ms = 0
                self.player.set_time(seek_to)
                cur = seek_to
                self._reset_position_fallback_clock(seek_to)
                used_clock_fallback = False

            if dur > 0:
                cur = max(0, min(int(cur), int(dur)))
            else:
                cur = max(0, int(cur))

            if self._pending_start_paused:
                self._pending_start_paused = False
                self._last_media_position_ms = max(0, int(cur))
                self._reset_position_fallback_clock(self._last_media_position_ms)
                self.player.pause()
                self._last_state = "paused"
                self._set_audio_spectrum_active(False)
                self.spectrum_updated.emit([0.015] * 32)
                if dur > 0 and cur >= 0:
                    self.position_changed.emit(cur, dur)
                self.state_changed.emit("paused")
                return

            if self._last_state != "playing":
                self._last_state = "playing"
                self._set_audio_spectrum_active(True)
                self.state_changed.emit("playing")

            # Position is useful even before LibVLC knows the media length.
            # Previously the UI received no position_changed signal until dur > 0,
            # leaving the elapsed-time label stuck at 00:00 for streams/files whose
            # duration is unknown or reported late.
            if cur > 0 or dur > 0:
                # Keep the fallback anchor tied to real VLC readings. When
                # VLC's clock is stuck at zero, let monotonic time advance it.
                if not used_clock_fallback and cur > 0:
                    self._reset_position_fallback_clock(cur)
                self._last_media_position_ms = max(0, int(cur))
                if dur > 0:
                    self._last_media_duration_ms = max(0, int(dur))
                self.position_changed.emit(cur, max(0, int(dur)))

        elif state == self.vlc.State.Paused:
            self._pending_start_paused = False
            if self._last_state != "paused":
                self._last_state = "paused"
                self._set_audio_spectrum_active(False)
                self.spectrum_updated.emit([0.015] * 32)
                self.state_changed.emit("paused")

        elif state == self.vlc.State.Ended:
            if self._crossfade_player is not None:
                return
            if self._last_state != "ended":
                self._last_state = "ended"
                self._set_audio_spectrum_active(False)
                self.spectrum_updated.emit([0.015] * 32)
                self.state_changed.emit("ended")

        elif state == self.vlc.State.Stopped:
            # Some LibVLC builds report Stopped after natural EOF instead of
            # Ended. Distinguish that from an explicit user stop using the last
            # position observed while playback was still active.
            duration = self._last_media_duration_ms
            position = self._last_media_position_ms
            if (
                self._crossfade_player is None
                and self._last_state == "playing"
                and duration > 0
                and position >= max(0, duration - 2200)
            ):
                self._last_state = "ended"
                self._set_audio_spectrum_active(False)
                self.spectrum_updated.emit([0.015] * 32)
                self.state_changed.emit("ended")

        elif state == getattr(self.vlc.State, "NothingSpecial", object()):
            if (
                self._last_state in ("opening", "buffering")
                and self._opening_started_at
                and time.monotonic() - self._opening_started_at
                >= self._opening_timeout_seconds
            ):
                self._last_state = "error"
                self._pending_start_paused = False
                self._set_audio_spectrum_active(False)
                try:
                    self.player.stop()
                except Exception:
                    logger.debug("Could not stop a timed-out LibVLC input", exc_info=True)
                self.error_occurred.emit(
                    "Поток не перешёл к воспроизведению за "
                    f"{self._opening_timeout_seconds:.0f} секунд. Входной поток остановлен."
                )
                self.state_changed.emit("error")

        elif state == self.vlc.State.Error:
            if self._last_state != "error":
                self._last_state = "error"
                self.error_occurred.emit(f"Ошибка декодирования файла: {os.path.basename(self.current_path)}")

    def release(self):
        self.poll_timer.stop()
        self._cancel_crossfade()
        self._spectrum_shutdown_requested = True
        self._spectrum_wanted = False
        self._spectrum_restart_requested = False
        # Application shutdown coordinates the worker through closeEvent; this
        # bounded wait is a final safety net for direct engine release callers.
        self._stop_audio_spectrum(wait=True)
        if self.player:
            self.player.stop()
            self.player.release()
        if self.equalizer and self.vlc:
            self.vlc.libvlc_audio_equalizer_release(self.equalizer)
        if self.instance:
            self.instance.release()
