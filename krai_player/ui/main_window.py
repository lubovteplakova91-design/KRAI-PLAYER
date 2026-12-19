import ctypes
import os
import json
import random
import re
import unicodedata
import sys
import platform
import logging
import tempfile
import time
from datetime import datetime, timezone

try:
    import comtypes
    from pycaw.pycaw import AudioUtilities
except Exception:
    comtypes = None
    AudioUtilities = None

from PySide6.QtCore import Qt, QSize, QPoint, QTimer, QPropertyAnimation, QEasingCurve, QAbstractNativeEventFilter, QCoreApplication, QEvent, Signal, QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest
from PySide6.QtGui import QColor, QIcon, QPixmap, QImage, QKeySequence, QShortcut, QDragEnterEvent, QDropEvent, QCursor, QFont, QFontMetrics, QDesktopServices, QPainter, QPalette, QPen, QBrush
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QBoxLayout, QLabel, QPushButton, QSplitter, QSizePolicy,
    QFrame, QStackedWidget, QLineEdit, QComboBox, QSlider, QProgressBar, QFileDialog,
    QScrollArea, QGridLayout, QListWidget, QListWidgetItem, QInputDialog,
    QCheckBox, QMenu, QGraphicsOpacityEffect, QMessageBox, QKeySequenceEdit, QStyledItemDelegate, QTabWidget, QStyle, QStyleOptionViewItem
)
from ..core.database import MediaDatabase
from ..core.metadata import extract_metadata, classify_file, LibraryScannerWorker
from ..core.engine import KraiPlaybackEngine, EQ_PRESETS
from ..core.constants import DEFAULT_VOLUME, KEYBOARD_VOLUME_STEP
from ..core.online_music import create_online_providers
from ..core.online_credentials import OnlineCredentialStore
from ..core.radio_browser import RadioBrowserProvider
from ..core.radio_library import RadioLibrary
from ..core.iptv import (
    IPTVLibrary, parse_xmltv, load_m3u_file, current_programme,
    match_xmltv_channel_id, stream_url_identity, ALLOWED_STREAM_SCHEMES,
    RUSSIAN_CATALOG_URL,
)
from ..core.audio_visualizer import AudioSpectrumWorker
from ..core.music_taxonomy import GENRE_TREE, MOOD_TAGS, add_custom_genre, genre_names, genre_tags
from .theme import BLACK_NEON_QSS, PALETTE_OPTIONS, GRADIENT_OPTIONS, build_theme_qss
from .widgets import apply_neon_glow, format_ms, format_track_position, ClickableLabel, NeonVisualizerWidget, NeonToast, PremiumIconButton, make_premium_icon
from .online_worker import OnlineSearchWorker, clear_online_search_cache
from .radio_worker import RadioSearchWorker, RadioClickWorker
from .iptv_worker import IPTVImportWorker
from .discovery_worker import DiscoveryWorker

logger = logging.getLogger(__name__)


DEFAULT_CONFIGURABLE_SHORTCUTS = {
    "play_pause": "Space",
    "next_track": "N",
    "previous_track": "P",
    "mute": "M",
}

CONFIGURABLE_SHORTCUT_LABELS = {
    "play_pause": "Воспроизведение / пауза",
    "next_track": "Следующий трек",
    "previous_track": "Предыдущий трек",
    "mute": "Выкл. / вкл. звук",
}

WINDOWS_RESERVED_SHORTCUTS = (
    "Alt+Tab", "Alt+F4", "Ctrl+Alt+Delete", "Ctrl+Alt+Del",
    "Ctrl+Shift+Esc", "Meta+L",
)

KRAI_RESERVED_SHORTCUTS = (
    "Right", "Left", "Up", "Down", "Ctrl+M", "Ctrl+O",
    "Ctrl+Right", "Ctrl+Left", "PageDown", "PageUp", "F", "Esc",
)


def _radio_station_row_text(station: dict) -> str:
    """Keep the station name distinct from its searchable directory metadata."""
    station = station if isinstance(station, dict) else {}
    title = " ".join(str(station.get("title") or "Без названия").split())
    metadata = [
        " ".join(str(station.get(key) or "").split())
        for key in ("country", "state", "language", "tags")
    ]
    metadata = [value for value in metadata if value]
    detail = " · ".join(metadata) or "Метаданные станции не указаны"
    if len(detail) > 150:
        detail = detail[:147].rstrip() + "…"
    return f"{title}\n{detail}"


def _shortcut_text(sequence) -> str:
    """Return a stable portable representation for comparing persisted shortcuts."""
    key_sequence = sequence if isinstance(sequence, QKeySequence) else QKeySequence(str(sequence or ""))
    return key_sequence.toString(QKeySequence.PortableText).strip()


def validate_shortcut_bindings(bindings: dict) -> tuple[bool, str]:
    """Reject empty, duplicate and operating-system/application-reserved bindings."""
    used = {}
    reserved = {
        "".join(_shortcut_text(value).casefold().split()): value
        for value in (*WINDOWS_RESERVED_SHORTCUTS, *KRAI_RESERVED_SHORTCUTS)
    }
    for action in DEFAULT_CONFIGURABLE_SHORTCUTS:
        sequence = bindings.get(action)
        text = _shortcut_text(sequence)
        if not text:
            return False, f"Не задано сочетание: {CONFIGURABLE_SHORTCUT_LABELS[action]}"
        canonical = "".join(text.casefold().split())
        if canonical in reserved:
            return False, f"Сочетание {text} зарезервировано системой или KRAI PLAYER"
        if canonical in used:
            other = CONFIGURABLE_SHORTCUT_LABELS[used[canonical]]
            return False, f"Сочетание {text} уже назначено: {other}"
        used[canonical] = action
    return True, ""


def _read_native_message(message):
    """Return the Windows MSG for a Qt nativeEvent pointer, or None off Windows."""
    if sys.platform != "win32":
        return None
    try:
        from ctypes import wintypes
        return ctypes.cast(
            ctypes.c_void_p(int(message)),
            ctypes.POINTER(wintypes.MSG),
        ).contents
    except Exception:
        return None


def _ensure_video_surface_clip_children(hwnd: int) -> bool:
    """Enable WS_CLIPCHILDREN on the HWND used as LibVLC's native host."""
    if sys.platform != "win32" or int(hwnd or 0) <= 0:
        return False

    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        is_window = user32.IsWindow
        is_window.argtypes = [ctypes.c_void_p]
        is_window.restype = ctypes.c_int
        native_handle = ctypes.c_void_p(int(hwnd))
        if not is_window(native_handle):
            return False

        get_name = "GetWindowLongPtrW" if ctypes.sizeof(ctypes.c_void_p) == 8 else "GetWindowLongW"
        set_name = "SetWindowLongPtrW" if ctypes.sizeof(ctypes.c_void_p) == 8 else "SetWindowLongW"
        get_style = getattr(user32, get_name)
        set_style = getattr(user32, set_name)
        get_style.argtypes = [ctypes.c_void_p, ctypes.c_int]
        get_style.restype = ctypes.c_ssize_t
        set_style.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
        set_style.restype = ctypes.c_ssize_t

        current_style = int(get_style(native_handle, -16))  # GWL_STYLE
        clip_children = 0x02000000  # WS_CLIPCHILDREN
        if current_style & clip_children:
            return True

        set_style(native_handle, -16, current_style | clip_children)
        updated_style = int(get_style(native_handle, -16))
        if not updated_style & clip_children:
            raise OSError("WS_CLIPCHILDREN could not be applied to the video host HWND")

        set_window_pos = user32.SetWindowPos
        set_window_pos.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            ctypes.c_uint,
        ]
        set_window_pos.restype = ctypes.c_int
        # Notify Windows that the native style changed without moving or resizing.
        flags = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020
        if not set_window_pos(native_handle, None, 0, 0, 0, 0, flags):
            raise OSError(ctypes.get_last_error(), "SetWindowPos(SWP_FRAMECHANGED) failed")
        return True
    except Exception:
        logger.exception("Could not enable WS_CLIPCHILDREN for video host HWND %#x", int(hwnd))
        return False


class WindowsMasterVolume:
    """Read and control the Windows default playback device master volume."""

    def __init__(self):
        if platform.system() != "Windows" or AudioUtilities is None or comtypes is None:
            raise RuntimeError("Windows Core Audio is unavailable")
        self._com_initialized = False
        self._closed = False
        comtypes.CoInitialize()
        self._com_initialized = True
        self._device = None
        self._device_id = None
        self._endpoint = None
        try:
            self._device = AudioUtilities.GetSpeakers()
            self._device_id = getattr(self._device, "id", None)
            self._endpoint = self._device.EndpointVolume
        except Exception:
            self.close()
            raise

    def close(self):
        """Release Core Audio references and balance this thread's COM apartment."""
        if self._closed:
            return
        self._closed = True
        self._endpoint = None
        self._device = None
        if self._com_initialized:
            self._com_initialized = False
            try:
                comtypes.CoUninitialize()
            except Exception:
                logger.exception("Could not uninitialize the Windows Core Audio COM apartment")

    def refresh_endpoint(self):
        """Follow Windows default-device changes instead of polling a stale endpoint."""
        device = AudioUtilities.GetSpeakers()
        device_id = getattr(device, "id", None)
        if device_id and device_id != self._device_id:
            self._device = device
            self._device_id = device_id
            self._endpoint = device.EndpointVolume
        return self._endpoint

    def get_muted(self):
        return bool(self._endpoint.GetMute())

    def set_muted(self, muted):
        muted = bool(muted)
        self._endpoint.SetMute(muted, None)
        return muted

    def get_percent(self):
        return max(0, min(100, int(round(
            float(self._endpoint.GetMasterVolumeLevelScalar()) * 100
        ))))

    def set_percent(self, value):
        percent = max(0, min(100, int(value)))
        self._endpoint.SetMasterVolumeLevelScalar(percent / 100.0, None)
        return percent


def _decode_native_media_command(message_code, wparam, lparam):
    """Map Windows media and hardware-volume messages to KRAI commands."""
    message_code = int(message_code)
    wparam = int(wparam)
    lparam = int(lparam)

    if message_code == 0x0319:  # WM_APPCOMMAND
        command = (lparam >> 16) & 0x07FF  # GET_APPCOMMAND_LPARAM / APPCOMMAND_MASK
        return {
            8: "mute",                 # APPCOMMAND_VOLUME_MUTE
            9: -KEYBOARD_VOLUME_STEP,  # APPCOMMAND_VOLUME_DOWN
            10: KEYBOARD_VOLUME_STEP,  # APPCOMMAND_VOLUME_UP
            11: "next",                # APPCOMMAND_MEDIA_NEXTTRACK
            12: "previous",            # APPCOMMAND_MEDIA_PREVIOUSTRACK
            13: "stop",                # APPCOMMAND_MEDIA_STOP
            14: "toggle",              # APPCOMMAND_MEDIA_PLAY_PAUSE
        }.get(command)

    if message_code in (0x0100, 0x0104):  # WM_KEYDOWN / WM_SYSKEYDOWN
        # Bit 30 indicates that the key was already down; ignore repeats.
        if lparam & (1 << 30):
            return None
        return {
            0xAD: "mute",                 # VK_VOLUME_MUTE
            0xAE: -KEYBOARD_VOLUME_STEP,  # VK_VOLUME_DOWN
            0xAF: KEYBOARD_VOLUME_STEP,   # VK_VOLUME_UP
            0xB0: "next",                 # VK_MEDIA_NEXT_TRACK
            0xB1: "previous",             # VK_MEDIA_PREV_TRACK
            0xB2: "stop",                 # VK_MEDIA_STOP
            0xB3: "toggle",               # VK_MEDIA_PLAY_PAUSE
        }.get(wparam)

    return None


def _native_media_volume_command(message):
    """Read Windows multimedia media keys from a native MSG."""
    msg = _read_native_message(message)
    if msg is None:
        return None
    return _decode_native_media_command(msg.message, msg.wParam, msg.lParam)


def _wheel_notches(delta):
    """Convert a signed wheel delta to whole 120-unit notches."""
    return int(int(delta) / 120)


def _set_fullscreen_video_layout_stretch(layout, surface, lists_container, fullscreen, saved=None):
    """Give the video the whole page and restore its library-row proportions."""
    surface_index = layout.indexOf(surface)
    lists_index = layout.indexOf(lists_container)
    if surface_index < 0 or lists_index < 0:
        return saved

    if fullscreen:
        original = (layout.stretch(surface_index), layout.stretch(lists_index))
        layout.setStretch(surface_index, 1)
        layout.setStretch(lists_index, 0)
        layout.invalidate()
        layout.activate()
        return original

    if saved is not None:
        layout.setStretch(surface_index, int(saved[0]))
        layout.setStretch(lists_index, int(saved[1]))
        layout.invalidate()
        layout.activate()
    return saved


def _fullscreen_widget_visible(widget) -> bool:
    """Return explicit Qt visibility, independent of hidden ancestor windows."""
    try:
        return not bool(widget.isHidden())
    except (RuntimeError, AttributeError):
        return False


def _iptv_playback_duration_confirmed(duration_seconds, required_seconds=5.0) -> bool:
    """Return true only when LibVLC has sustained uninterrupted playback for the threshold."""
    try:
        duration = float(duration_seconds)
        required = max(5.0, float(required_seconds))
    except (TypeError, ValueError):
        return False
    return duration >= required


def _normalize_volume_percent(value) -> int:
    """Clamp volume to 0–100 and snap every input method to an even 2% step."""
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        numeric = float(DEFAULT_VOLUME)
    numeric = max(0.0, min(100.0, numeric))
    return max(0, min(100, int(((numeric + 1.0) // 2.0) * 2)))


def _normalize_opacity_percent(value) -> int:
    """Clamp compact-window opacity to the supported 2-percent grid (10–100)."""
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        numeric = 100.0
    numeric = max(10.0, min(100.0, numeric))
    return max(10, min(100, int(((numeric + 1.0) // 2.0) * 2)))


def _format_audio_stats(info: dict) -> str:
    """Append available numeric/codec details without inventing missing metadata."""
    artist = str((info or {}).get("artist") or "")
    info = info or {}
    if info.get("media_type") != "audio":
        return artist
    details = []
    codec = str(info.get("codec") or "").strip().upper()
    if codec:
        details.append(codec)
    try:
        bitrate = int(info.get("bitrate", 0) or 0)
    except (TypeError, ValueError):
        bitrate = 0
    if bitrate > 0:
        details.append(f"{bitrate} кбит/с")
    return " · ".join([artist, *details]) if details else artist


def _video_actions_direction(panel_width: int):
    """Stack text actions before a video list panel becomes too narrow."""
    return QBoxLayout.TopToBottom if int(panel_width) < 380 else QBoxLayout.LeftToRight


def _music_splitter_orientation(available_width: int):
    """Use columns on roomy windows and stacked, scrollable panels when narrow."""
    return Qt.Vertical if int(available_width) < 900 else Qt.Horizontal


def _online_provider_status_label(provider_name: str, provider) -> str:
    """Describe whether a provider needs user credentials without implying live availability."""
    name = str(provider_name or "").strip()
    if name in {"Internet Archive", "MusicBrainz", "Apple iTunes", "ccMixter", "Wikimedia Commons"}:
        return f"{name} · ключ не требуется"
    if name == "Audius":
        return f"{name} · публичный API (ключ опционален)"
    if name == "Last.fm":
        configured = bool(getattr(provider, "api_key", ""))
    elif name == "Jamendo":
        configured = bool(getattr(provider, "client_id", ""))
    elif name == "SoundCloud":
        if not getattr(provider, "aggregation_approved", False):
            return f"{name} · отключён: требуется письменное разрешение"
        configured = bool(
            getattr(provider, "client_id", "")
            and getattr(provider, "client_secret", "")
        )
    else:
        configured = bool(
            getattr(provider, "client_id", "")
            or getattr(provider, "client_secret", "")
        )
    return (
        f"{name} · credentials настроены"
        if configured else f"{name} · нужны credentials"
    )


def _normalize_online_identity(value: str) -> str:
    """Normalize artist/title spelling for conservative cross-catalog matching."""
    text = unicodedata.normalize("NFKD", str(value or "")).casefold()
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = re.sub(r"\b(feat(?:uring)?|ft)\.?\b.*$", "", text)
    text = re.sub(r"[^\w]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def _online_source_snapshot(track: dict) -> dict:
    return {
        "provider": str(track.get("provider") or ""),
        "track_id": str(track.get("track_id") or ""),
        "source_url": str(track.get("source_url") or ""),
        "license_url": str(track.get("license_url") or ""),
        "stream_url": str(track.get("stream_url") or ""),
        "playback_status": str(track.get("playback_status") or ""),
    }


def _deduplicate_online_tracks(tracks: list[dict]) -> list[dict]:
    """Merge matching title/artist records while retaining each catalog source."""
    results = []
    buckets = {}
    for original in tracks:
        track = dict(original)
        key = (
            _normalize_online_identity(track.get("title", "")),
            _normalize_online_identity(track.get("artist", "")),
        )
        if not all(key):
            results.append(track)
            continue

        duplicate_index = None
        incoming_album = _normalize_online_identity(track.get("album", ""))
        for index in buckets.get(key, []):
            existing_album = _normalize_online_identity(results[index].get("album", ""))
            if incoming_album and existing_album and incoming_album != existing_album:
                continue
            duplicate_index = index
            break

        if duplicate_index is None:
            buckets.setdefault(key, []).append(len(results))
            results.append(track)
            continue

        existing = results[duplicate_index]
        alternate_sources = list(existing.get("alternate_sources") or [])
        incoming_source = _online_source_snapshot(track)
        existing_source = _online_source_snapshot(existing)
        known = {
            (source.get("provider"), source.get("track_id"))
            for source in alternate_sources
        }
        primary_key = (existing_source["provider"], existing_source["track_id"])
        incoming_key = (incoming_source["provider"], incoming_source["track_id"])
        if incoming_key != primary_key and incoming_key not in known:
            if (
                incoming_source["stream_url"].startswith("https://")
                and not existing_source["stream_url"].startswith("https://")
            ):
                alternate_sources.append(existing_source)
                alternate_sources.extend(track.get("alternate_sources") or [])
                track["alternate_sources"] = alternate_sources
                results[duplicate_index] = track
            else:
                alternate_sources.append(incoming_source)
                alternate_sources.extend(track.get("alternate_sources") or [])
                existing["alternate_sources"] = alternate_sources
    return results


def _online_track_display_label(track: dict) -> str:
    """Show URL resolution honestly; a returned URL is not proof the stream plays."""
    title = str(track.get("title") or "Untitled")
    artist = str(track.get("artist") or "Unknown artist")
    provider_names = [str(track.get("provider") or "")]
    provider_names.extend(
        str(source.get("provider") or "")
        for source in track.get("alternate_sources", [])
    )
    provider = " + ".join(dict.fromkeys(name for name in provider_names if name))
    duration = format_ms(track.get("duration_ms", 0))
    stream_url = str(track.get("stream_url") or "")
    availability = (
        "ссылка получена · доступ не проверен"
        if stream_url.startswith("https://")
        else "только метаданные · поток не предоставляется"
        if track.get("source_url")
        else "поток недоступен"
    )
    return f"{title} — {artist} · {provider} · {duration} · {availability}"




def _natural_sort_key(value: str):
    """Sort episode names naturally (S01E2 before S01E10)."""
    parts = re.split(r"(\d+)", str(value).casefold())
    return tuple((0, int(part)) if part.isdigit() else (1, part) for part in parts)


class MusicPlaylistWidget(QListWidget):
    """Music playlist that accepts files and folders dragged from Explorer."""

    paths_dropped = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setDragDropMode(QListWidget.DropOnly)
        self.setDropIndicatorShown(False)

    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event: QDropEvent):
        if not event.mimeData().hasUrls():
            super().dropEvent(event)
            return
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            self.paths_dropped.emit(paths)
            event.acceptProposedAction()
            return
        event.ignore()


class PlayingTrackIndicatorDelegate(QStyledItemDelegate):
    """Paint the complete playing row, independently from manual selection."""

    PLAYING_ROLE = Qt.UserRole + 1
    PLAYING_BACKGROUND = QColor("#344B5C")
    PLAYING_BORDER = QColor("#7898AD")

    def paint(self, painter, option, index):
        if not bool(index.data(self.PLAYING_ROLE)):
            super().paint(painter, option, index)
            return

        # Draw the complete row explicitly. Some platform styles ignore
        # backgroundBrush when an item is also selected or hovered.
        painter.save()
        painter.fillRect(option.rect, self.PLAYING_BACKGROUND)
        painter.restore()
        content_option = QStyleOptionViewItem(option)
        content_option.state &= ~(
            QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_MouseOver
        )
        content_option.palette.setColor(QPalette.ColorRole.Base, self.PLAYING_BACKGROUND)
        content_option.palette.setColor(QPalette.ColorRole.AlternateBase, self.PLAYING_BACKGROUND)
        content_option.palette.setColor(QPalette.ColorRole.Text, QColor("#FFFFFF"))
        content_option.palette.setColor(
            QPalette.ColorRole.HighlightedText, QColor("#FFFFFF")
        )
        content_option.backgroundBrush = QBrush(self.PLAYING_BACKGROUND)
        super().paint(painter, content_option, index)

        # A subtle outline distinguishes the playback state from a plain
        # manual selection without replacing the full-row fill with a stripe.
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(self.PLAYING_BORDER, 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(option.rect.adjusted(1, 1, -1, -1), 8, 8)
        painter.restore()


class IPTVVideoSurface(QWidget):
    """Native LibVLC host for IPTV; double-click uses the shared fullscreen controller."""
    double_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NativeWindow, True)
        self.setFocusPolicy(Qt.StrongFocus)

    def mouseDoubleClickEvent(self, event):
        self.double_clicked.emit()
        super().mouseDoubleClickEvent(event)


class VideoSurface(QWidget):
    """Native video widget that toggles fullscreen on a double-click."""

    def __init__(
        self, double_click_callback, context_menu_callback=None,
        pause_callback=None, volume_callback=None, parent=None,
        native_handle_changed_callback=None, geometry_changed_callback=None,
    ):
        super().__init__(parent)
        self._double_click_callback = double_click_callback
        self._context_menu_callback = context_menu_callback
        self._pause_callback = pause_callback
        self._volume_callback = volume_callback
        self._native_handle_changed_callback = native_handle_changed_callback
        self._geometry_changed_callback = geometry_changed_callback
        self._wheel_delta_accum = 0
        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.setInterval(230)
        self._click_timer.timeout.connect(self._toggle_pause_from_click)
        self.setFocusPolicy(Qt.StrongFocus)
        # LibVLC requires a stable, real native host HWND. Do not set
        # WA_DontCreateNativeAncestors here: Qt's native-ancestor chain is
        # intentionally retained for correct parent/child HWND composition.
        self.setAttribute(Qt.WA_NativeWindow, True)

    def showEvent(self, event):
        super().showEvent(event)
        self._log_native_geometry("show")
        callback = self._native_handle_changed_callback
        if callable(callback):
            # The QStackedWidget page is exposed now; defer until Qt completes
            # this show-event dispatch before querying the native HWND.
            QTimer.singleShot(0, callback)

    def hideEvent(self, event):
        # A pending single-click timer belongs to the old visible interaction;
        # never let it pause playback after the Video page has been hidden.
        self._click_timer.stop()
        # Do not call winId() while hidden: that could create a native HWND
        # solely for diagnostics. internalWinId() observes the existing one.
        try:
            parent = self.parentWidget()
            hwnd = int(self.internalWinId() or 0)
            logger.debug(
                "VideoSurface hide: existing_hwnd=%s parent=%r visible=%s",
                (hex(hwnd) if hwnd else None),
                parent.objectName() if parent else None,
                self.isVisible(),
            )
        except (RuntimeError, TypeError, ValueError):
            logger.debug("VideoSurface hide diagnostic unavailable", exc_info=True)
        super().hideEvent(event)

    def _log_native_geometry(self, event_name):
        try:
            host_hwnd = int(self.winId())
            owner = self.window()
            owner_hwnd = int(owner.winId()) if owner is not None else 0
            global_origin = self.mapToGlobal(QPoint(0, 0))
            screen = self.screen()
            engine = getattr(owner, "engine", None)
            bound_hwnd = int(getattr(engine, "video_widget_id", 0) or 0)
            logger.debug(
                "VideoSurface %s: rect=%s global_origin=(%s,%s) "
                "surface_hwnd=%s owner_hwnd=%s libvlc_hwnd=%s "
                "screen=%r screen_geometry=%s dpr=%s logical_dpi=%s",
                event_name, self.rect().getRect(), global_origin.x(), global_origin.y(),
                (hex(host_hwnd) if host_hwnd else None),
                (hex(owner_hwnd) if owner_hwnd else None),
                (hex(bound_hwnd) if bound_hwnd else None),
                (screen.name() if screen else None),
                (screen.geometry().getRect() if screen else None),
                (screen.devicePixelRatio() if screen else None),
                (screen.logicalDotsPerInch() if screen else None),
            )
        except (RuntimeError, TypeError, ValueError):
            logger.debug("VideoSurface geometry diagnostic unavailable", exc_info=True)

    def _notify_geometry_changed(self):
        callback = self._geometry_changed_callback
        if callable(callback):
            QTimer.singleShot(0, callback)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._log_native_geometry("resize")
        self._notify_geometry_changed()

    def moveEvent(self, event):
        super().moveEvent(event)
        self._log_native_geometry("move")
        self._notify_geometry_changed()

    def event(self, event):
        handled = super().event(event)
        if event.type() == QEvent.Type.ParentChange:
            try:
                parent = self.parentWidget()
                hwnd = int(self.internalWinId() or 0)
                logger.info(
                    "VideoSurface parent changed: parent=%r hwnd=%s",
                    parent.objectName() if parent else None,
                    (hex(hwnd) if hwnd else None),
                )
            except (RuntimeError, TypeError, ValueError):
                logger.debug("VideoSurface parent-change diagnostic unavailable", exc_info=True)
            callback = self._native_handle_changed_callback
            if callable(callback):
                QTimer.singleShot(0, callback)
        if event.type() == QEvent.Type.WinIdChange:
            if sys.platform == "win32":
                try:
                    _ensure_video_surface_clip_children(int(self.winId()))
                except (RuntimeError, TypeError, ValueError):
                    logger.exception("Could not inspect the recreated video surface HWND")
            callback = self._native_handle_changed_callback
            if callable(callback):
                QTimer.singleShot(0, callback)
        return handled

    def _handle_wheel_delta(self, delta):
        owner = self.window()
        if not (
            isinstance(owner, FullscreenWindow)
            or getattr(owner, "_is_fullscreen", False)
        ) or not self._volume_callback:
            return False
        self._wheel_delta_accum += int(delta)
        notches = _wheel_notches(self._wheel_delta_accum)
        if notches:
            self._wheel_delta_accum -= notches * 120
            self._volume_callback(notches * KEYBOARD_VOLUME_STEP)
        return True

    def nativeEvent(self, eventType, message):
        msg = _read_native_message(message)
        if msg is not None:
            code = int(msg.message)
            if code == 0x0201:  # WM_LBUTTONDOWN
                self._click_timer.start()
                self.setFocus(Qt.MouseFocusReason)
                return True, 0
            if code == 0x0203:  # WM_LBUTTONDBLCLK
                self._click_timer.stop()
                QTimer.singleShot(0, self._double_click_callback)
                return True, 0
            if code == 0x0202:  # WM_LBUTTONUP
                return True, 0
            if code == 0x0204:  # WM_RBUTTONDOWN
                if self._context_menu_callback:
                    self._context_menu_callback(QCursor.pos())
                return True, 0
            if code == 0x0205:  # WM_RBUTTONUP
                return True, 0
            if code == 0x020A:  # WM_MOUSEWHEEL
                if self._handle_wheel_delta(ctypes.c_short((int(msg.wParam) >> 16) & 0xFFFF).value):
                    return True, 0

        command = _native_media_volume_command(message)
        if command is not None:
            if command == "toggle":
                if self._pause_callback:
                    self._pause_callback()
            elif self._volume_callback:
                self._volume_callback(command)
            return True, 0
        return super().nativeEvent(eventType, message)

    def wheelEvent(self, event):
        if self._handle_wheel_delta(event.angleDelta().y()):
            event.accept()
            return
        super().wheelEvent(event)

    def _toggle_pause_from_click(self):
        if self._pause_callback:
            self._pause_callback()

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton and self._context_menu_callback:
            self._context_menu_callback(event.globalPosition().toPoint())
            event.accept()
            return
        if event.button() == Qt.LeftButton:
            self._click_timer.start()
            self.setFocus(Qt.MouseFocusReason)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._click_timer.stop()
            QTimer.singleShot(0, self._double_click_callback)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Space and not event.isAutoRepeat():
            if self._pause_callback:
                self._pause_callback()
            event.accept()
            return
        super().keyPressEvent(event)


class StableVolumeSlider(QSlider):
    """Volume slider that does not jump when the mouse wheel passes over it."""

    def wheelEvent(self, event):
        # Volume changes only by deliberate dragging/clicking or media-key input.
        # Wheel scrolling over the metallic track must not nudge its value.
        event.accept()


def _style_chrome_volume_slider(slider: QSlider):
    """Metallic capsule groove and silver circular thumb for the volume control."""
    slider.setObjectName("ChromeVolumeSlider")
    slider.setRange(0, 100)
    slider.setSingleStep(2)
    slider.setPageStep(2)
    slider.setTracking(True)
    slider.setInvertedAppearance(False)
    slider.setInvertedControls(False)
    slider.setCursor(Qt.PointingHandCursor)
    slider.setStyleSheet("""
        QSlider#ChromeVolumeSlider::groove:horizontal {
            height: 8px;
            background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                stop:0 #101519, stop:0.22 #56616A, stop:0.55 #242B31, stop:1 #090C0F);
            border: 1px solid #AEB8BF;
            border-top: 1px solid #F4F7F9;
            border-radius: 5px;
        }
        QSlider#ChromeVolumeSlider::sub-page:horizontal {
            background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                stop:0 #F7F9FA, stop:0.36 #B7C0C6, stop:1 #68747C);
            border-radius: 4px;
        }
        QSlider#ChromeVolumeSlider::add-page:horizontal {
            background: transparent;
            border-radius: 4px;
        }
        QSlider#ChromeVolumeSlider::handle:horizontal {
            width: 18px; height: 18px; margin: -7px 0; border-radius: 9px;
            background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                stop:0 #FFFFFF, stop:0.18 #B9C2C8, stop:0.48 #59636B,
                stop:0.72 #E7ECEF, stop:1 #707C84);
            border: 1px solid #F8FAFB;
        }
        QSlider#ChromeVolumeSlider::handle:horizontal:hover {
            border: 1px solid #FFFFFF;
        }
    """)


class FullscreenWindow(QWidget):
    """Fullscreen video host with an auto-hidden, mouse-triggered control overlay."""

    CONTROLS_HEIGHT = 154
    BOTTOM_HOTZONE = 180
    HIDE_DELAY_MS = 2200

    def __init__(
        self, exit_callback, volume_callback=None, parent=None,
        show_now_playing=False, transparent_overlay=False
    ):
        super().__init__(parent, Qt.Window)
        self._transparent_overlay = bool(transparent_overlay)
        if self._transparent_overlay:
            # This window is only a transparent controller above the player.
            # The LibVLC VideoSurface must remain parented to the main window.
            self.setWindowFlags(
                Qt.Window | Qt.FramelessWindowHint
                | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
            )
            self.setAttribute(Qt.WA_TranslucentBackground, True)
            self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            self.setAttribute(Qt.WA_ShowWithoutActivating, True)
            self.setStyleSheet("background: transparent;")
        self._exit_callback = exit_callback
        self._volume_callback = volume_callback
        self._controls_overlay = None
        self._controls_effect = None
        self._controls_animation = None
        self._hide_after_fade = False
        self._last_cursor_position = None
        self._mouse_tracking_active = False
        self._screen_change_window = None
        self._wheel_delta_accum = 0

        self._hide_controls_timer = QTimer(self)
        self._hide_controls_timer.setSingleShot(True)
        self._hide_controls_timer.timeout.connect(self._hide_controls_if_idle)

        self._volume_osd_hide_timer = QTimer(self)
        self._volume_osd_hide_timer.setSingleShot(True)
        self._volume_osd_hide_timer.timeout.connect(self._fade_volume_osd_out)

        # Polling the global cursor also works when VLC owns a native child HWND
        # and Qt does not receive ordinary mouse-move events from the video area.
        self._cursor_poll_timer = QTimer(self)
        self._cursor_poll_timer.setInterval(80)
        self._cursor_poll_timer.timeout.connect(self._poll_cursor_position)
        self._build_volume_osd()
        if show_now_playing:
            self._build_now_playing_overlay()

    def _build_volume_osd(self):
        self._volume_osd = QFrame(self)
        self._volume_osd.setObjectName("FullscreenVolumeOSD")
        self._volume_osd.setFixedSize(292, 88)
        self._volume_osd.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._volume_osd.setStyleSheet("""
            QFrame#FullscreenVolumeOSD {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 rgba(68, 80, 92, 238), stop:0.16 rgba(31, 40, 49, 236),
                    stop:1 rgba(13, 19, 25, 238));
                border: 1px solid rgba(224, 235, 244, 0.38);
                border-top: 1px solid rgba(255, 255, 255, 0.58);
                border-radius: 17px;
            }
            QFrame#FullscreenVolumeOSD QLabel {
                color: #F1F5F8;
                background: transparent;
                border: none;
            }
            QFrame#FullscreenVolumeOSD QLabel#VolumeOSDTitle {
                color: #AEBBC6;
                font-size: 10px;
                font-weight: 800;
                letter-spacing: 1px;
            }
            QFrame#FullscreenVolumeOSD QLabel#VolumeOSDValue {
                color: #FFFFFF;
                font-size: 20px;
                font-weight: 800;
            }
            QFrame#FullscreenVolumeOSD QProgressBar {
                background: rgba(194, 207, 218, 0.20);
                border: 1px solid rgba(222, 232, 240, 0.18);
                border-radius: 4px;
                min-height: 7px;
                max-height: 7px;
                text-align: center;
            }
            QFrame#FullscreenVolumeOSD QProgressBar::chunk {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #8293A1, stop:0.55 #C9D5DE, stop:1 #FFFFFF);
                border-radius: 3px;
            }
        """)
        layout = QVBoxLayout(self._volume_osd)
        layout.setContentsMargins(17, 10, 17, 11)
        layout.setSpacing(5)
        header = QHBoxLayout()
        self._volume_osd_title = QLabel("ГРОМКОСТЬ")
        self._volume_osd_title.setObjectName("VolumeOSDTitle")
        self._volume_osd_value = QLabel(f"{DEFAULT_VOLUME}%")
        self._volume_osd_value.setObjectName("VolumeOSDValue")
        header.addWidget(self._volume_osd_title)
        header.addStretch()
        header.addWidget(self._volume_osd_value)
        layout.addLayout(header)
        self._volume_osd_bar = QProgressBar()
        self._volume_osd_bar.setRange(0, 100)
        self._volume_osd_bar.setValue(DEFAULT_VOLUME)
        self._volume_osd_bar.setTextVisible(False)
        layout.addWidget(self._volume_osd_bar)
        self._volume_bar_animation = QPropertyAnimation(
            self._volume_osd_bar, b"value", self
        )
        self._volume_bar_animation.setDuration(240)
        self._volume_bar_animation.setEasingCurve(QEasingCurve.OutCubic)

        self._volume_osd_effect = QGraphicsOpacityEffect(self._volume_osd)
        self._volume_osd_effect.setOpacity(0.0)
        self._volume_osd.setGraphicsEffect(self._volume_osd_effect)
        self._volume_osd_animation = QPropertyAnimation(
            self._volume_osd_effect, b"opacity", self
        )
        self._volume_osd_animation.setDuration(190)
        self._volume_osd_animation.setEasingCurve(QEasingCurve.OutCubic)
        self._volume_osd_animation.finished.connect(self._on_volume_osd_animation_finished)
        self._volume_osd_hiding = False
        self._volume_osd.hide()

    def _build_now_playing_overlay(self):
        """Show track metadata as clean, right-aligned text without a card."""
        self._now_playing_overlay = QFrame(self)
        self._now_playing_overlay.setObjectName("VisualizerNowPlaying")
        self._now_playing_overlay.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._now_playing_overlay.setStyleSheet("""
            QFrame#VisualizerNowPlaying {
                background: transparent;
                border: none;
            }
            QFrame#VisualizerNowPlaying QLabel {
                color: #F4F7F9;
                background: transparent;
                border: none;
            }
            QLabel#VisualizerNowPlayingTitle {
                font-size: 13px;
                font-weight: 700;
            }
        """)
        self._now_playing_overlay.setFixedWidth(520)
        self._now_playing_overlay.setMinimumHeight(30)
        layout = QVBoxLayout(self._now_playing_overlay)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._now_playing_title = QLabel("Трек не выбран")
        self._now_playing_title.setObjectName("VisualizerNowPlayingTitle")
        self._now_playing_title.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._now_playing_title.setWordWrap(True)
        self._now_playing_title.setTextInteractionFlags(Qt.NoTextInteraction)
        layout.addWidget(self._now_playing_title)
        self._position_now_playing_overlay()

    def set_now_playing(self, title):
        if not getattr(self, "_now_playing_overlay", None):
            return
        self._now_playing_title.setText(str(title or "Без названия"))
        self._now_playing_title.setToolTip(str(title or ""))
        self._position_now_playing_overlay()
        self._now_playing_overlay.raise_()

    def _position_now_playing_overlay(self):
        if not getattr(self, "_now_playing_overlay", None):
            return
        # Small title-only label in the top-right corner; no artist or panel.
        right_margin = 32
        available_width = max(180, self.width() - right_margin - 18)
        self._now_playing_overlay.setFixedWidth(min(520, available_width))
        self._now_playing_overlay.adjustSize()
        x = max(18, self.width() - self._now_playing_overlay.width() - right_margin)
        y = 24
        self._now_playing_overlay.move(x, y)
        self._now_playing_overlay.raise_()

    def _position_volume_osd(self):
        if not getattr(self, "_volume_osd", None):
            return
        x = max(12, (self.width() - self._volume_osd.width()) // 2)
        y = max(24, self.height() - self.CONTROLS_HEIGHT - self._volume_osd.height() - 24)
        self._volume_osd.move(x, y)

    def show_volume_indicator(self, value, muted=False):
        value = max(0, min(100, int(value)))
        self._volume_osd_title.setText("ЗВУК ВЫКЛЮЧЕН" if muted else "ГРОМКОСТЬ")
        self._volume_osd_value.setText("OFF" if muted else f"{value}%")
        self._volume_bar_animation.stop()
        self._volume_bar_animation.setStartValue(self._volume_osd_bar.value())
        self._volume_bar_animation.setEndValue(0 if muted else value)
        self._volume_bar_animation.start()
        self._position_volume_osd()
        self._volume_osd_hiding = False
        self._volume_osd_hide_timer.start(1050)
        if not self._volume_osd.isVisible():
            self._volume_osd.show()
        self._volume_osd.raise_()
        self._volume_osd_animation.stop()
        self._volume_osd_animation.setStartValue(self._volume_osd_effect.opacity())
        self._volume_osd_animation.setEndValue(1.0)
        self._volume_osd_animation.start()

    def _fade_volume_osd_out(self):
        if not self._volume_osd.isVisible():
            return
        self._volume_osd_hiding = True
        self._volume_osd_animation.stop()
        self._volume_osd_animation.setStartValue(self._volume_osd_effect.opacity())
        self._volume_osd_animation.setEndValue(0.0)
        self._volume_osd_animation.start()

    def _on_volume_osd_animation_finished(self):
        if self._volume_osd_hiding and self._volume_osd_effect.opacity() <= 0.01:
            self._volume_osd.hide()

    def _handle_volume_wheel(self, delta):
        self._wheel_delta_accum += int(delta)
        notches = _wheel_notches(self._wheel_delta_accum)
        if notches and self._volume_callback:
            self._wheel_delta_accum -= notches * 120
            self._volume_callback(notches * KEYBOARD_VOLUME_STEP)

    def set_controls_overlay(self, overlay):
        self._controls_overlay = overlay
        # Keep controls in a separate translucent tool window above VLC.
        # Animate only this overlay window's opacity, never the video/native
        # HWND, to avoid black compositing artifacts.
        # The controller and transport overlay must share the application's
        # native owner tree. Unowned top-level tool windows can be independently
        # hidden or reordered by Windows when the fullscreen owner is minimized,
        # restored, or when VLC changes its child-window Z-order.
        overlay_parent = self.parentWidget() if self._transparent_overlay else self
        if overlay_parent is None:
            overlay_parent = self
        overlay.setParent(
            overlay_parent,
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint,
        )
        overlay.setAttribute(Qt.WA_TranslucentBackground, True)
        self._position_controls_overlay()
        overlay.setWindowOpacity(0.0)
        overlay.hide()
        self._controls_animation = QPropertyAnimation(
            overlay, b"windowOpacity", self
        )
        self._controls_animation.setDuration(240)
        self._controls_animation.setEasingCurve(QEasingCurve.OutCubic)
        self._controls_animation.finished.connect(self._on_controls_fade_finished)

    def _position_controls_overlay(self):
        overlay = self._controls_overlay
        if not overlay:
            return

        # Qt geometry is expressed in device-independent (logical) pixels.
        # Keep the panel's size and local bottom offset in that same space;
        # Qt applies the active monitor's device-pixel ratio at the native
        # window boundary. Never multiply these values by DPR ourselves.
        panel_height = min(
            max(1, int(self.CONTROLS_HEIGHT)),
            max(1, int(self.height())),
        )
        panel_width = max(1, int(self.width()))
        local_y = max(0, int(self.height()) - panel_height)

        if overlay.isWindow():
            # The transport panel is a Qt.Tool top-level window even though
            # setParent(self, Qt.Tool) retains an owner relationship. Its
            # setGeometry() therefore needs virtual-desktop/global coordinates.
            # Resolve the fullscreen host's global origin first, then add the
            # local bottom offset. This also handles monitors with negative or
            # non-zero virtual-desktop origins.
            origin = self.mapToGlobal(QPoint(0, 0))
            x = int(origin.x())
            y = int(origin.y()) + local_y
        else:
            # A true child widget is positioned in its parent's local space.
            x = 0
            y = local_y

        overlay.setGeometry(x, y, panel_width, panel_height)
        # Both the fullscreen host and transport window are topmost on Windows.
        # Raising the separate tool HWND keeps the controls above VLC's native
        # child video HWND without reparenting VideoSurface or changing VLC.
        overlay.raise_()

    def _fade_controls(self, visible):
        if not self._controls_overlay or not self._controls_animation:
            return
        self._controls_animation.stop()
        self._hide_after_fade = not visible
        if visible:
            if not self._controls_overlay.isVisible():
                self._controls_overlay.setWindowOpacity(0.0)
                self._controls_overlay.show()
            self._controls_overlay.raise_()
        self._controls_animation.setStartValue(
            self._controls_overlay.windowOpacity()
        )
        self._controls_animation.setEndValue(1.0 if visible else 0.0)
        self._controls_animation.start()

    def suspend_for_owner_minimize(self):
        """Stop overlay timers while the main owner is minimized, preserving tracking intent."""
        if not self._mouse_tracking_active:
            return
        self._cursor_poll_timer.stop()
        self._hide_controls_timer.stop()
        if self._controls_animation:
            self._controls_animation.stop()
        if self._controls_overlay:
            self._controls_overlay.hide()
        logger.debug(
            "Fullscreen controls suspended for owner minimize: "
            "controller_visible=%s overlay_visible=%s overlay_geometry=%s",
            self.isVisible(),
            bool(self._controls_overlay and self._controls_overlay.isVisible()),
            (
                self._controls_overlay.geometry().getRect()
                if self._controls_overlay else None
            ),
        )

    def restore_after_owner_restore(self):
        """Re-show the controller and transport overlay after the owner is restored."""
        if not self._mouse_tracking_active or not self._controls_overlay:
            return
        if not self.isVisible():
            self.show()
        self.raise_()
        self._last_cursor_position = QCursor.pos()
        self._position_controls_overlay()
        self._cursor_poll_timer.start()
        self._show_controls()
        logger.debug(
            "Fullscreen controls restored after owner state change: "
            "controller_visible=%s overlay_visible=%s overlay_geometry=%s opacity=%.2f",
            self.isVisible(),
            self._controls_overlay.isVisible(),
            self._controls_overlay.geometry().getRect(),
            self._controls_overlay.windowOpacity(),
        )

    def start_mouse_tracking(self):
        self._mouse_tracking_active = True
        self.restore_after_owner_restore()

    def nativeEvent(self, eventType, message):
        msg = _read_native_message(message)
        if msg is not None and int(msg.message) == 0x020A:  # WM_MOUSEWHEEL
            self._handle_volume_wheel(ctypes.c_short((int(msg.wParam) >> 16) & 0xFFFF).value)
            return True, 0
        command = _native_media_volume_command(message)
        if command is not None and self._volume_callback:
            self._volume_callback(command)
            return True, 0
        return super().nativeEvent(eventType, message)

    def wheelEvent(self, event):
        self._handle_volume_wheel(event.angleDelta().y())
        event.accept()

    def stop_mouse_tracking(self):
        self._mouse_tracking_active = False
        self._cursor_poll_timer.stop()
        self._hide_controls_timer.stop()
        if self._controls_animation:
            self._controls_animation.stop()
        if self._controls_overlay:
            self._controls_overlay.hide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._position_volume_osd()
        self._position_now_playing_overlay()
        self._position_controls_overlay()

    def moveEvent(self, event):
        super().moveEvent(event)
        self._position_controls_overlay()

    def showEvent(self, event):
        super().showEvent(event)
        # A window can be shown before Windows finishes assigning it to the
        # target monitor. Reposition after show and whenever QWindow reports a
        # monitor transition; geometry and DPR are always taken from Qt's
        # current logical coordinate space.
        handle = self.windowHandle()
        if handle is not None and handle is not self._screen_change_window:
            if self._screen_change_window is not None:
                try:
                    self._screen_change_window.screenChanged.disconnect(
                        self._on_screen_changed
                    )
                except (RuntimeError, TypeError):
                    pass
            handle.screenChanged.connect(self._on_screen_changed)
            self._screen_change_window = handle
        self._position_controls_overlay()
        if self._mouse_tracking_active:
            self.restore_after_owner_restore()

    def hideEvent(self, event):
        # Windows may hide owned tool windows independently while the main
        # application is minimized. Explicitly synchronize the controller's
        # children and stop timers that could act on a hidden window.
        self.suspend_for_owner_minimize()
        super().hideEvent(event)

    def _on_screen_changed(self, _screen):
        self._position_controls_overlay()

    def _poll_cursor_position(self):
        position = QCursor.pos()
        if position == self._last_cursor_position:
            return

        self._last_cursor_position = position
        local_position = self.mapFromGlobal(position)
        if not self.rect().contains(local_position):
            return

        # Reveal the transport panel when the pointer approaches the bottom
        # edge, rather than on every movement anywhere over the video.
        # Keep it visible while the pointer is over the controls; otherwise
        # fade it out after the cursor has been idle for the normal delay.
        bottom_hotzone_top = max(0, self.height() - self.BOTTOM_HOTZONE)
        if local_position.y() >= bottom_hotzone_top:
            self._show_controls()
            self._hide_controls_timer.start(self.HIDE_DELAY_MS)
        elif self._controls_overlay and self._controls_overlay.isVisible():
            self._hide_controls_timer.start(self.HIDE_DELAY_MS)

    def _show_controls(self):
        if not self._controls_overlay:
            return

        self._hide_after_fade = False
        self._hide_controls_timer.stop()
        if not self._controls_overlay.isVisible():
            self._controls_overlay.setWindowOpacity(0.0)
            self._controls_overlay.show()
        self._controls_overlay.raise_()
        self._controls_animation.stop()
        self._controls_animation.setStartValue(
            self._controls_overlay.windowOpacity()
        )
        self._controls_animation.setEndValue(1.0)
        self._controls_animation.start()
        # Keep a single hide deadline after every reveal, including restore and
        # mouse movement at the bottom edge.
        self._hide_controls_timer.start(self.HIDE_DELAY_MS)

    def _hide_controls_if_idle(self):
        if not self._controls_overlay or not self._controls_overlay.isVisible():
            return

        if self._controls_overlay.geometry().contains(QCursor.pos()):
            self._hide_controls_timer.start(900)
            return

        self._fade_controls(False)

    def _on_controls_fade_finished(self):
        if (
            self._hide_after_fade
            and self._controls_overlay
            and self._controls_overlay.windowOpacity() <= 0.01
        ):
            self._controls_overlay.hide()

    def closeEvent(self, event):
        event.ignore()
        self._exit_callback()


class FullscreenInputEventFilter(QAbstractNativeEventFilter):
    """Route global Windows input to fullscreen playback before VLC's HWND consumes it."""

    def __init__(self, owner):
        super().__init__()
        self._owner = owner
        # Track the physical Space press until WM_KEYUP. This is more reliable
        # than relying only on the Windows auto-repeat bit in lParam.
        self._space_key_down = False
        self._last_volume_dispatch = None

    def _consume_volume_command(self, command, message):
        """Apply one physical volume press even if Windows reports both message forms."""
        timestamp = getattr(message, "time", None)
        if timestamp is not None:
            current_time = int(timestamp) & 0xFFFFFFFF
            previous = self._last_volume_dispatch
            if previous is not None:
                previous_time, previous_command = previous
                elapsed = (current_time - previous_time) & 0xFFFFFFFF
                if previous_command == command and elapsed <= 40:
                    return
            self._last_volume_dispatch = (current_time, command)
        self._owner.handle_media_key(command)

    def nativeEventFilter(self, eventType, message):
        if sys.platform != "win32":
            return False, 0
        msg = _read_native_message(message)
        if msg is None:
            return False, 0

        message_id = int(msg.message)
        video_window = getattr(self._owner, "_fullscreen_window", None)

        # Handle hardware volume keys before LibVLC's child HWND or Windows'
        # default app-command routing can apply a parallel gain. KRAI then
        # deliberately updates the master endpoint, with LibVLC at unity gain.
        volume_command = None
        if message_id == 0x0319:  # WM_APPCOMMAND
            volume_command = _decode_native_media_command(
                message_id, msg.wParam, msg.lParam
            )
            if volume_command in ("mute", KEYBOARD_VOLUME_STEP, -KEYBOARD_VOLUME_STEP):
                self._consume_volume_command(volume_command, msg)
                return True, 0
        elif message_id in (0x0100, 0x0104):  # WM_KEYDOWN / WM_SYSKEYDOWN
            # Consume both first presses and key-repeat messages for the three
            # dedicated volume VKs so Windows never applies a parallel system gain.
            if int(msg.wParam) in (0xAD, 0xAE, 0xAF):
                volume_command = _decode_native_media_command(
                    message_id, msg.wParam, msg.lParam
                )
                if volume_command is not None and not (int(msg.lParam) & (1 << 30)):
                    self._consume_volume_command(volume_command, msg)
                return True, 0

        # VLC can own the native HWND and consume mouse messages before the
        # QWidget handler. Catch the double-click globally while the Video page
        # is active, then defer the fullscreen toggle until dispatch completes.
        if message_id == 0x0203 and getattr(self._owner, "_current_page_key", "") in ("video", "iptv"):
            surface = (
                getattr(self._owner, "iptv_video_surface", None)
                if getattr(self._owner, "_current_page_key", "") == "iptv"
                else getattr(self._owner, "video_surface", None)
            )
            try:
                raw_hwnd = msg.hwnd
                target_hwnd = int(getattr(raw_hwnd, "value", raw_hwnd) or 0)
                surface_hwnd = int(surface.winId()) if surface is not None else 0
                is_child = False
                if target_hwnd and surface_hwnd and target_hwnd != surface_hwnd:
                    is_child = bool(
                        ctypes.windll.user32.IsChild(
                            ctypes.c_void_p(surface_hwnd),
                            ctypes.c_void_p(target_hwnd),
                        )
                    )
                is_surface = bool(
                    target_hwnd and surface_hwnd
                    and (target_hwnd == surface_hwnd or is_child)
                )
            except (AttributeError, OSError, TypeError, ValueError):
                is_surface = False
            if is_surface:
                if hasattr(surface, "_click_timer"):
                    surface._click_timer.stop()
                QTimer.singleShot(0, self._owner.toggle_fullscreen)
                return True, 0

        # VLC renders into a native child HWND and can consume Space before Qt shortcuts.
        # Toggle on the first key-down (not on release), then ignore every
        # repeat until the matching key-up. This makes a quick tap work exactly
        # like a long press: one physical press produces one state transition.
        if message_id == 0x0101 and int(msg.wParam) == 0x20:  # WM_KEYUP: Space
            if self._space_key_down:
                self._space_key_down = False
                return True, 0

        if message_id in (0x0100, 0x0104):  # WM_KEYDOWN / WM_SYSKEYDOWN
            key = int(msg.wParam)
            if key == 0x1B and (getattr(self._owner, "_is_fullscreen", False) or getattr(self._owner, "_iptv_fullscreen", False)):
                # VLC's native child HWND can consume Esc before Qt shortcuts.
                if not (int(msg.lParam) & (1 << 30)):
                    self._owner.exit_fullscreen()
                return True, 0
            if key == 0x20:
                focus = self._owner.focusWidget()
                is_text_input = bool(
                    focus and any(
                        focus.inherits(class_name)
                        for class_name in (
                            "QLineEdit", "QTextEdit", "QPlainTextEdit",
                            "QComboBox", "QSpinBox"
                        )
                    )
                )
                # Match the normal application shortcut in every playback mode,
                # not only while VLC video output owns the keyboard focus.
                if not is_text_input:
                    if not self._space_key_down:
                        self._space_key_down = True
                        self._owner._handle_space_shortcut()
                    return True, 0
            if self._owner._should_capture_video_space():
                ctrl_down = bool(ctypes.windll.user32.GetKeyState(0x11) & 0x8000)
                if key in (0x21, 0x22):  # PageUp / PageDown
                    if not (int(msg.lParam) & (1 << 30)):
                        (self._owner.play_previous if key == 0x21 else self._owner.play_next)()
                    return True, 0
                if ctrl_down and key in (0x25, 0x27):  # Ctrl+Left / Ctrl+Right
                    if not (int(msg.lParam) & (1 << 30)):
                        (self._owner.play_previous if key == 0x25 else self._owner.play_next)()
                    return True, 0
                if key in (0x26, 0x28):  # Up / Down volume
                    if not (int(msg.lParam) & (1 << 30)):
                        self._owner.handle_media_key(KEYBOARD_VOLUME_STEP if key == 0x26 else -KEYBOARD_VOLUME_STEP)
                    return True, 0

        if message_id != 0x020A:  # WM_MOUSEWHEEL
            return False, 0

        window = video_window
        if not window or not window.isVisible():
            if getattr(self._owner, "_is_fullscreen", False) and self._owner.isFullScreen():
                window = self._owner
            else:
                window = getattr(self._owner, "_visualizer_fullscreen_window", None)
        if not window or not window.isVisible():
            return False, 0

        local_position = window.mapFromGlobal(QCursor.pos())
        if not window.rect().contains(local_position):
            return False, 0
        controls = getattr(window, "_controls_overlay", None)
        if controls and controls.isVisible() and controls.geometry().contains(QCursor.pos()):
            # Leave the visible transport panel's sliders to handle their own wheel input.
            return False, 0

        delta = ctypes.c_short((int(msg.wParam) >> 16) & 0xFFFF).value
        if window is self._owner:
            self._owner.handle_media_key(_wheel_notches(delta) * 5)
        else:
            window._handle_volume_wheel(delta)
        return True, 0


class KraiMainWindow(QMainWindow):
    def __init__(self, logo_path: str, initial_files: list[str] | None = None):
        super().__init__()
        self.logo_path = logo_path
        self.db = MediaDatabase()
        self._show_remaining_time = self.db.get_setting('time_display_mode', 'elapsed') == 'remaining'
        self.engine = KraiPlaybackEngine(self)
        self.scanner: LibraryScannerWorker | None = None
        self.play_queue: list[dict] = []
        self._music_playlist_items: list[dict] | None = None
        self._music_view_dirty = True
        self._video_playlist_items: list[dict] = []
        self._pending_folder_scans: list[tuple[list[str], str | None]] = []
        self._active_video_queue_folder: str | None = None
        self.queue_index: int = -1
        self.shuffle_enabled = self.db.get_setting("shuffle", "0") == "1"
        self.repeat_mode = self.db.get_setting("repeat_mode", "off")
        self._is_seeking = False
        self._is_fullscreen = False
        self._iptv_fullscreen = False
        self._video_output_rebind_generation = 0
        self._video_page_layout_sync_generation = 0
        self._video_geometry_sync_pending = False
        self._visualizer_fullscreen = False
        self._visualizer_fullscreen_window = None
        self._mini_mode = False
        self._normal_window_size = None
        self._normal_minimum_size = None
        self._last_saved_pos = 0
        self._tab_playback_state: dict[str, dict | None] = {"video": None, "music": None}
        self._current_page_key = "video"
        self._crossfade_starting = False
        self.online_credential_store = OnlineCredentialStore()
        self.online_providers = create_online_providers(
            self.online_credential_store.load()
        )
        self.radio_provider = RadioBrowserProvider()
        self.radio_library = RadioLibrary(self.db)
        self.iptv_library = IPTVLibrary(self.db)
        self.iptv_channels = self.iptv_library.channels()
        self.iptv_epg_channels = {}
        self.iptv_programmes = []
        self.iptv_current_channel = None
        self.iptv_import_worker = None
        self.iptv_import_generation = 0
        self.iptv_queued_import = None
        self.iptv_selected_channel_url = ""
        self.iptv_refresh_queue = []
        self.iptv_filter_debounce = QTimer(self)
        self.iptv_filter_debounce.setSingleShot(True)
        self.iptv_filter_debounce.setInterval(180)
        self.iptv_filter_debounce.timeout.connect(self._refresh_iptv_lists_now)
        self.iptv_epg_filter_debounce = QTimer(self)
        self.iptv_epg_filter_debounce.setSingleShot(True)
        self.iptv_epg_filter_debounce.setInterval(180)
        self.iptv_epg_filter_debounce.timeout.connect(self._refresh_iptv_epg_list_now)
        self.iptv_reconnect_attempt = 0
        self.iptv_reconnect_generation = 0
        self.iptv_playback_generation = 0
        self.iptv_playing_since = 0.0
        self.iptv_audio_monitor = None
        self._iptv_audio_probe_wanted = False
        self._iptv_audio_probe_restart = False
        self.iptv_audio_probe_samples = 0
        self.iptv_audio_probe_peak = 0.0
        self.iptv_audio_probe_generation = 0
        self.iptv_audio_probe_error = False
        self.radio_worker: RadioSearchWorker | None = None
        self.radio_click_workers: set[RadioClickWorker] = set()
        self.discovery_worker: DiscoveryWorker | None = None
        try:
            self.custom_music_genres = json.loads(self.db.get_setting("custom_music_genres", "[]"))
            if not isinstance(self.custom_music_genres, list):
                self.custom_music_genres = []
        except (TypeError, ValueError):
            self.custom_music_genres = []
        self.radio_stations: list[dict] = []
        self.current_radio_station: dict | None = None
        self._radio_play_generation = 0
        self._radio_reconnect_attempt = 0
        self._radio_reconnect_delays = (2, 4, 8, 15, 30)
        self._radio_reconnect_enabled = False
        self._radio_reconnect_pending = False
        self.online_provider_enabled = {}
        for provider_name, provider in self.online_providers.items():
            default_enabled = not (
                provider_name == "SoundCloud"
                and not getattr(provider, "aggregation_approved", False)
            )
            saved_enabled = self.db.get_setting(
                f"online_provider_enabled_{provider_name}",
                "1" if default_enabled else "0",
            ) == "1"
            self.online_provider_enabled[provider_name] = (
                saved_enabled and default_enabled
            )
        self.online_test_worker: OnlineSearchWorker | None = None
        self.online_tracks: list[dict] = []
        self.online_worker: OnlineSearchWorker | None = None
        self._online_artwork_manager = QNetworkAccessManager(self)
        self._online_artwork_manager.setTransferTimeout(8000)
        self._online_artwork_replies = {}
        self._radio_artwork_replies = {}
        self.iptv_artwork_replies = {}
        self.iptv_logo_cache = {}
        self.iptv_logo_pending = set()
        self._radio_check_worker = None
        self._shutdown_requested = False
        self._ab_repeat_a_ms = None
        self._ab_repeat_b_ms = None
        self._ab_repeat_seek_in_progress = False

        self.setWindowTitle("KRAI PLAYER — Premium Silver")
        self.setMinimumSize(680, 420)
        available_geometry = self.screen().availableGeometry()
        initial_width = min(1380, max(680, int(available_geometry.width() * 0.92)))
        initial_height = min(860, max(420, int(available_geometry.height() * 0.90)))
        self.resize(initial_width, initial_height)
        if os.path.exists(logo_path):
            self.setWindowIcon(QIcon(logo_path))
        self.setAcceptDrops(True)
        self.setStyleSheet(BLACK_NEON_QSS)

        self._build_ui()
        self._connect_signals()
        self._setup_shortcuts()
        self._init_windows_volume_sync()
        self._restore_saved_settings()
        self._refresh_repeat_icon()
        self._fullscreen_input_filter = FullscreenInputEventFilter(self)
        app = QCoreApplication.instance()
        if app is not None:
            app.installNativeEventFilter(self._fullscreen_input_filter)
        self.refresh_all_views()

        if self.db.get_setting("auto_scan_on_start", "1") == "1" and self.db.get_watched_folders():
            QTimer.singleShot(700, lambda: self.start_folder_scan(self.db.get_watched_folders()))
        if initial_files:
            QTimer.singleShot(300, lambda: self.open_external_paths(initial_files))
        QTimer.singleShot(1200, self._restore_saved_iptv_epg)
        if self.db.get_setting("iptv_auto_start_last", "0") == "1":
            QTimer.singleShot(2500, self._restore_last_iptv_channel)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() != QEvent.Type.WindowStateChange:
            return
        if not getattr(self, "_is_fullscreen", False) and not getattr(self, "_iptv_fullscreen", False):
            return

        fullscreen_window = (
            getattr(self, "_iptv_fullscreen_window", None)
            if getattr(self, "_iptv_fullscreen", False)
            else getattr(self, "_fullscreen_window", None)
        )
        if fullscreen_window is None:
            return

        if self.isMinimized():
            fullscreen_window.suspend_for_owner_minimize()
            return

        # Run after the native minimize/restore state transition has completed.
        # This is event-queue ordering, not a timing delay: an owned Qt.Tool HWND
        # can be hidden by Windows without the transparent controller receiving
        # its own showEvent, so the main owner must explicitly restore it.
        QTimer.singleShot(0, self._restore_fullscreen_controls_after_owner_restore)

    def _restore_fullscreen_controls_after_owner_restore(self):
        if (
            (not getattr(self, "_is_fullscreen", False) and not getattr(self, "_iptv_fullscreen", False))
            or self.isMinimized()
            or not self.isVisible()
        ):
            return
        fullscreen_window = (
            getattr(self, "_iptv_fullscreen_window", None)
            if getattr(self, "_iptv_fullscreen", False)
            else getattr(self, "_fullscreen_window", None)
        )
        if fullscreen_window is None:
            return
        if not fullscreen_window.isVisible():
            fullscreen_window.show()
        fullscreen_window.restore_after_owner_restore()

    def showEvent(self, event):
        super().showEvent(event)
        # Follow monitor/DPI changes; Qt may recreate native video HWNDs when
        # the window crosses screens, so remeasure and bind after that event.
        # Defer QWindow.signal hookup until the native show/WM_SIZE dispatch
        # has completed. On Windows screenChanged can fire from inside showEvent;
        # querying HWND/layout or repositioning a tool window re-entrantly there
        # can crash Qt's native window procedure.
        if not getattr(self, "_screen_tracking_connect_pending", False) and getattr(
            self, "_screen_signal_window", None
        ) is None:
            self._screen_tracking_connect_pending = True
            timer = getattr(self, "_screen_tracking_connect_timer", None)
            if timer is None:
                timer = QTimer(self)
                timer.setSingleShot(True)
                timer.setInterval(250)
                timer.timeout.connect(self._connect_main_window_screen_tracking)
                self._screen_tracking_connect_timer = timer
            timer.start()
        # The first visible page gets its final size only after QMainWindow's
        # show/layout pass. Re-activate nested layouts and bind LibVLC to the
        # surface that is actually on screen; construction-time geometry can
        # still be the pre-show, zero-sized placeholder.
        if getattr(self, "_current_page_key", "video") == "video":
            self._schedule_video_page_layout_sync()

    def _connect_main_window_screen_tracking(self):
        self._screen_tracking_connect_pending = False
        if getattr(self, "_shutdown_requested", False):
            return False
        try:
            handle = self.windowHandle()
            if handle is None or getattr(self, "_screen_signal_window", None) is handle:
                return False
            handle.screenChanged.connect(self._queue_main_window_screen_changed)
            self._screen_signal_window = handle
            return True
        except (RuntimeError, AttributeError):
            logger.debug("Could not connect fullscreen screen-change signal", exc_info=True)
            return False

    def _queue_main_window_screen_changed(self, screen):
        # Coalesce to the latest monitor and run only after Qt completes its
        # native QWindow::screenChanged event.
        self._pending_main_window_screen = screen
        timer = getattr(self, "_screen_change_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(0)
            timer.timeout.connect(self._apply_pending_main_window_screen_change)
            self._screen_change_timer = timer
        timer.start()

    def _apply_pending_main_window_screen_change(self):
        screen = getattr(self, "_pending_main_window_screen", None)
        self._pending_main_window_screen = None
        if screen is not None:
            self._on_main_window_screen_changed(screen)

    def _on_main_window_screen_changed(self, screen):
        logger.info(
            "Main window screen changed: name=%s geometry=%s available=%s dpr=%s dpi=%s",
            screen.name() if screen else None,
            screen.geometry().getRect() if screen else None,
            screen.availableGeometry().getRect() if screen else None,
            screen.devicePixelRatio() if screen else None,
            screen.logicalDotsPerInch() if screen else None,
        )
        if getattr(self, "_is_fullscreen", False):
            overlay = getattr(self, "_fullscreen_window", None)
            if overlay is not None and screen is not None:
                overlay.setGeometry(screen.geometry())
                position = getattr(overlay, "_position_controls_overlay", None)
                if callable(position):
                    position()
            queue_sync = getattr(self, "_queue_fullscreen_video_geometry_sync", None)
            if callable(queue_sync):
                queue_sync()
        if getattr(self, "_iptv_fullscreen", False):
            overlay = getattr(self, "_iptv_fullscreen_window", None)
            if overlay is not None and screen is not None:
                overlay.setGeometry(screen.geometry())
                position = getattr(overlay, "_position_controls_overlay", None)
                if callable(position):
                    position()
            schedule_sync = getattr(self, "_schedule_iptv_fullscreen_layout_sync", None)
            if callable(schedule_sync) and not getattr(self, "_iptv_layout_sync_pending", False):
                schedule_sync(force=False)
        surface = (
            getattr(self, "iptv_video_surface", None)
            if getattr(self, "_iptv_fullscreen", False)
            else getattr(self, "video_surface", None)
        )
        page = (
            getattr(self, "_iptv_page", None)
            if getattr(self, "_iptv_fullscreen", False)
            else getattr(self, "_video_page", None)
        )
        log_snapshot = getattr(self, "_log_fullscreen_geometry_snapshot", None)
        if surface is not None and page is not None and callable(log_snapshot):
            log_snapshot("screen-changed", surface, page)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refresh_transport_text_elision()
        self._sync_video_action_layouts()
        if getattr(self, "_is_fullscreen", False):
            self._queue_fullscreen_video_geometry_sync()
        if getattr(self, "_iptv_fullscreen", False) and not getattr(self, "_iptv_layout_sync_pending", False):
            self._schedule_iptv_fullscreen_layout_sync(force=False)
        splitter = getattr(self, "music_splitter", None)
        pages = getattr(self, "pages", None)
        if splitter is None or pages is None:
            return
        # Keep both the equalizer and playlist usable: switch to a vertical,
        # scrollable composition before the two columns become cramped.
        available_width = max(0, pages.width())
        orientation = _music_splitter_orientation(available_width)
        if splitter.orientation() != orientation:
            splitter.setOrientation(orientation)
            if orientation == Qt.Vertical:
                splitter.setSizes([470, 300])
            else:
                splitter.setSizes([430, max(300, available_width - 440)])

    def _refresh_transport_text_elision(self):
        """Keep the transport readable and expose the complete title in a tooltip."""
        for label in (
            getattr(self, "now_title_lbl", None),
            getattr(self, "now_sub_lbl", None),
        ):
            if label is None:
                continue
            full_text = str(label.property("fullText") or label.toolTip() or label.text())
            label.setToolTip(full_text)
            width = max(0, label.contentsRect().width())
            if width:
                label.setText(QFontMetrics(label.font()).elidedText(
                    full_text, Qt.ElideRight, width
                ))

    def _build_ui(self):
        central = QWidget()
        central.setObjectName("CentralRoot")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.main_content = QWidget()
        body = QHBoxLayout(self.main_content)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setMinimumWidth(190)
        self.sidebar.setMaximumWidth(245)
        self.sidebar.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        side_lay = QVBoxLayout(self.sidebar)
        side_lay.setContentsMargins(16, 20, 16, 16)
        side_lay.setSpacing(8)

        brand = QHBoxLayout()
        if os.path.exists(self.logo_path):
            lbl = QLabel()
            lbl.setPixmap(QPixmap(self.logo_path).scaled(42, 42, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            brand.addWidget(lbl)
        krai_lbl = QLabel("KRAI PLAYER")
        krai_lbl.setStyleSheet("font-size: 18px; font-weight: 900; color: #F3F6F8;")
        apply_neon_glow(krai_lbl, "#C7D2DC", 12)
        brand.addWidget(krai_lbl)
        side_lay.addLayout(brand)
        side_lay.addSpacing(12)

        self.nav_buttons = {}
        for key, text in [
            ("video", "🎬   Видео"),
            ("music", "🎵   Музыка"),
            ("online", "🌐   Онлайн музыка"),
            ("radio", "📻   Онлайн радио"),
            ("iptv", "📺   IPTV"),
            ("settings", "⚙   Настройки"),
        ]:
            btn = QPushButton(text)
            btn.setProperty("class", "NavBtn")
            btn.clicked.connect(lambda checked=False, k=key: self.switch_page(k))
            side_lay.addWidget(btn)
            self.nav_buttons[key] = btn

        side_lay.addStretch()
        open_f = QPushButton("+ Открыть файл")
        open_f.setProperty("class", "NeonPrimary")
        open_f.clicked.connect(self.dialog_open_files)
        side_lay.addWidget(open_f)

        add_d = QPushButton("+ Добавить папку")
        add_d.setProperty("class", "NeonSecondary")
        add_d.clicked.connect(self.dialog_add_folder)
        side_lay.addWidget(add_d)
        body.addWidget(self.sidebar)

        right_col = QVBoxLayout()
        self._right_col_layout = right_col
        right_col.setContentsMargins(20, 16, 20, 12)
        right_col.setSpacing(14)

        top_bar = QHBoxLayout()
        self.page_header_lbl = QLabel("Видео")
        self.page_header_lbl.setStyleSheet("font-size: 24px; font-weight: 800; color: #FFFFFF;")
        top_bar.addWidget(self.page_header_lbl)
        self.scan_status_lbl = QLabel("")
        self.scan_status_lbl.setStyleSheet("color: #AEBBC6; font-size: 10px;")
        self.scan_status_lbl.setMaximumWidth(190)
        self.scan_status_lbl.setMinimumWidth(0)
        self.scan_status_lbl.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        top_bar.addWidget(self.scan_status_lbl)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("🔍 Поиск фильмов, треков, исполнителей...")
        self.search_input.setMinimumWidth(120)
        self.search_input.setMaximumWidth(420)
        self.search_input.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.search_input.textChanged.connect(self.refresh_all_views)
        top_bar.addWidget(self.search_input)

        self.sort_combo = QComboBox()
        for label, val in [
            ("Дата добавления: новые сначала", "added_at_desc"),
            ("Дата добавления: старые сначала", "added_at_asc"),
            ("По названию (А-Я)", "title_asc"),
            ("По исполнителю", "artist_asc"),
            ("По длительности", "duration_desc"),
            ("Недавно открытые", "recent_desc"),
        ]:
            self.sort_combo.addItem(label, val)
        saved_sort = self.db.get_setting("media_sort_order", "added_at_desc")
        saved_sort_index = self.sort_combo.findData(saved_sort)
        if saved_sort_index >= 0:
            self.sort_combo.setCurrentIndex(saved_sort_index)
        self.sort_combo.setMinimumContentsLength(12)
        self.sort_combo.setMinimumWidth(120)
        self.sort_combo.setMaximumWidth(260)
        self.sort_combo.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.sort_combo.currentIndexChanged.connect(self._on_sort_changed)
        top_bar.addWidget(self.sort_combo)
        right_col.addLayout(top_bar)

        self.pages = QStackedWidget()
        self.pages.setObjectName("MainPageStack")
        self.pages.addWidget(self._build_video_page())
        self.pages.addWidget(self._build_music_page())
        self.pages.addWidget(self._build_online_page())
        self.pages.addWidget(self._build_radio_page())
        self.pages.addWidget(self._build_iptv_page())
        self.pages.addWidget(self._build_settings_page())
        right_col.addWidget(self.pages, 1)

        body.addLayout(right_col, 1)
        root.addWidget(self.main_content, 1)
        self._build_transport_bar(root)
        self.switch_page("video")

    def _build_video_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("VideoPage")
        lay = QVBoxLayout(page)
        self.video_surface = VideoSurface(
            self.toggle_fullscreen,
            self.show_video_context_menu,
            self.engine.toggle_play_pause,
            self.handle_media_key,
            native_handle_changed_callback=self._on_video_surface_native_handle_changed,
            geometry_changed_callback=self._on_video_surface_geometry_changed,
        )
        self.video_surface.setObjectName("VideoSurface")
        self.video_surface.setMinimumHeight(220)
        self.video_surface.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._video_page = page
        self._video_page_layout = lay
        self.video_surface.setStyleSheet("background-color: #000000; border: 1px solid rgba(210,223,234,0.30); border-radius: 12px;")
        self.video_surface.setAttribute(Qt.WA_NativeWindow, True)
        lay.addWidget(self.video_surface, 3)

        # A dedicated seek bar stays visible in the Video page while the
        # shared transport bar is reserved for the Music page.
        self.video_seek_panel = QFrame()
        self.video_seek_panel.setObjectName("VideoSeekBar")
        self.video_seek_panel.setFixedHeight(42)
        self.video_seek_panel.setStyleSheet("""
            QFrame#VideoSeekBar {
                background: rgba(18, 25, 32, 218);
                border: 1px solid rgba(210, 223, 234, 0.22);
                border-radius: 9px;
            }
            QFrame#VideoSeekBar QLabel {
                color: #DCE5EC;
                background: transparent;
                border: none;
                font-size: 11px;
                font-weight: 700;
            }
            QFrame#VideoSeekBar QSlider::groove:horizontal {
                height: 6px;
                background: rgba(157, 174, 187, 0.30);
                border-radius: 3px;
            }
            QFrame#VideoSeekBar QSlider::sub-page:horizontal {
                background: #AEBBC6;
                border-radius: 3px;
            }
            QFrame#VideoSeekBar QSlider::add-page:horizontal {
                background: rgba(157, 174, 187, 0.20);
                border-radius: 3px;
            }
            QFrame#VideoSeekBar QSlider::handle:horizontal {
                width: 14px;
                margin: -5px 0;
                border-radius: 7px;
                background: #F3F6F8;
                border: 1px solid #8797A4;
            }
            QFrame#VideoSeekBar QSlider::handle:horizontal:hover {
                background: #FFFFFF;
                border: 1px solid #D7E0E7;
            }
            QFrame#VideoSeekBar QSlider:disabled {
                opacity: 0.45;
            }
        """)
        video_seek_layout = QHBoxLayout(self.video_seek_panel)
        video_seek_layout.setContentsMargins(13, 2, 13, 2)
        video_seek_layout.setSpacing(10)

        self.video_cur_time_lbl = QLabel("00:00")
        self.video_cur_time_lbl.setObjectName("VideoSeekCurrentTime")
        self.video_cur_time_lbl.setFixedWidth(52)
        self.video_cur_time_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        video_seek_layout.addWidget(self.video_cur_time_lbl)

        self.video_seek_slider = QSlider(Qt.Horizontal)
        self.video_seek_slider.setObjectName("VideoSeekSlider")
        self.video_seek_slider.setRange(0, 1000)
        self.video_seek_slider.setEnabled(False)
        self.video_seek_slider.setCursor(Qt.PointingHandCursor)
        self.video_seek_slider.setToolTip("Перемотка фильма")
        self.video_seek_slider.sliderPressed.connect(
            lambda: setattr(self, "_is_seeking", True)
        )
        self.video_seek_slider.sliderMoved.connect(self.on_video_seek_moved)
        self.video_seek_slider.sliderReleased.connect(self.on_video_seek_released)
        video_seek_layout.addWidget(self.video_seek_slider, 1)

        self.video_remaining_time_lbl = QLabel("−00:00")
        self.video_remaining_time_lbl.setObjectName("VideoSeekRemainingTime")
        self.video_remaining_time_lbl.setFixedWidth(56)
        self.video_remaining_time_lbl.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        video_seek_layout.addWidget(self.video_remaining_time_lbl)

        lay.addWidget(self.video_seek_panel)

        tools = QFrame()
        tools.setProperty("class", "GlassPanel")
        tl = QVBoxLayout(tools)
        tl.setContentsMargins(10, 7, 10, 7)
        tl.setSpacing(6)
        video_meta_row = QHBoxLayout()
        self.video_meta_lbl = QLabel("Видео не выбрано")
        self.video_meta_lbl.setWordWrap(True)
        self.video_meta_lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        video_meta_row.addWidget(self.video_meta_lbl, 1)
        tl.addLayout(video_meta_row)
        video_options_row = QHBoxLayout()
        video_options_row.setSpacing(8)
        self.audio_track_combo = QComboBox()
        self.audio_track_combo.currentIndexChanged.connect(
            lambda: self.engine.set_audio_track(
                -1 if self.audio_track_combo.currentData() is None
                else int(self.audio_track_combo.currentData())
            )
        )
        video_options_row.addWidget(QLabel("Аудио:"))
        self.audio_track_combo.setMinimumWidth(70)
        video_options_row.addWidget(self.audio_track_combo, 1)

        self.sub_track_combo = QComboBox()
        self.sub_track_combo.currentIndexChanged.connect(
            lambda: self.engine.set_subtitle_track(
                -1 if self.sub_track_combo.currentData() is None
                else int(self.sub_track_combo.currentData())
            )
        )
        video_options_row.addWidget(QLabel("Субтитры:"))
        self.sub_track_combo.setMinimumWidth(70)
        video_options_row.addWidget(self.sub_track_combo, 1)
        tl.addLayout(video_options_row)
        video_actions_row = QHBoxLayout()
        video_actions_row.setSpacing(8)

        sub_btn = QPushButton("Файл SRT/ASS")
        sub_btn.setProperty("class", "NeonSecondary")
        sub_btn.clicked.connect(self.dialog_load_subtitle)
        video_actions_row.addWidget(sub_btn)

        self.rate_combo = QComboBox()
        for r in ("0.5x", "0.75x", "1.0x", "1.25x", "1.5x", "2.0x"):
            self.rate_combo.addItem(r, float(r.rstrip("x")))
        self.rate_combo.setCurrentText("1.0x")
        self.rate_combo.currentIndexChanged.connect(lambda: self.engine.set_rate(float(self.rate_combo.currentData() or 1.0)))
        video_actions_row.addWidget(QLabel("Скорость:"))
        video_actions_row.addWidget(self.rate_combo)

        fs_btn = QPushButton("⛶ Полный экран")
        fs_btn.setProperty("class", "NeonPrimary")
        fs_btn.clicked.connect(self.toggle_fullscreen)
        video_actions_row.addWidget(fs_btn)
        tl.addLayout(video_actions_row)
        self._video_tools_panel = tools
        lay.addWidget(tools)

        # Keep the library and the current series queue separate: clearing the
        # queue must never remove media from the library or from disk.
        # A QWidget wrapper is required here: hiding only the two child panels
        # leaves their nested QHBoxLayout in the page layout's size negotiation.
        # On Windows that row can keep a stale minimum/size hint and reappear as
        # a large blank strip after leaving fullscreen.
        lists_container = QFrame(page)
        lists_container.setObjectName("VideoListsContainer")
        lists_container.setFrameShape(QFrame.NoFrame)
        lists_container.setStyleSheet(
            "QFrame#VideoListsContainer { background:transparent; border:none; }"
        )
        self._video_lists_container = lists_container
        lists_row = QHBoxLayout(lists_container)
        lists_row.setContentsMargins(0, 0, 0, 0)
        lists_row.setSpacing(10)
        self._video_lists_layout = lists_row

        library_panel = QFrame()
        library_panel.setProperty("class", "GlassPanel")
        library_layout = QVBoxLayout(library_panel)
        library_layout.setContentsMargins(10, 8, 10, 10)
        library_layout.setSpacing(6)
        library_header = QHBoxLayout()
        library_title = QLabel("МЕДИАТЕКА ВИДЕО")
        library_title.setStyleSheet("color: #C7D2DC; font-size: 10px; font-weight: 800; letter-spacing: 1px;")
        library_header.addWidget(library_title)
        library_header.addStretch()
        self.video_library_count_lbl = QLabel("0 видео")
        self.video_library_count_lbl.setStyleSheet("color: #AEBBC6; font-size: 10px;")
        library_header.addWidget(self.video_library_count_lbl)
        library_layout.addLayout(library_header)

        library_actions = QHBoxLayout()
        library_actions.setSpacing(5)
        self._video_library_actions_layout = library_actions
        self._video_library_panel = library_panel
        self.video_select_all_btn = QPushButton("Выбрать всё")
        self.video_select_all_btn.setProperty("class", "GlassButton")
        self.video_select_all_btn.setToolTip("Выбрать все видео в медиатеке или снять выделение")
        self.video_select_all_btn.clicked.connect(self.toggle_video_library_select_all)
        library_actions.addWidget(self.video_select_all_btn)

        self.video_delete_selected_btn = QPushButton("Удалить выбранное")
        self.video_delete_selected_btn.setProperty("class", "GlassButton")
        self.video_delete_selected_btn.setToolTip("Убрать выбранные записи из медиатеки; файлы на диске останутся")
        self.video_delete_selected_btn.clicked.connect(self.delete_selected_video_media)
        library_actions.addWidget(self.video_delete_selected_btn)

        self.video_clear_library_btn = QPushButton("Очистить медиатеку")
        self.video_clear_library_btn.setProperty("class", "NeonSecondary")
        self.video_clear_library_btn.setToolTip("Убрать все видео из медиатеки, не удаляя файлы и очередь просмотра")
        self.video_clear_library_btn.clicked.connect(self.clear_video_library)
        library_actions.addWidget(self.video_clear_library_btn)
        library_layout.addLayout(library_actions)

        self.video_library_selection_lbl = QLabel("Выбрано: 0")
        self.video_library_selection_lbl.setStyleSheet("color: #AEBBC6; font-size: 10px;")
        library_layout.addWidget(self.video_library_selection_lbl)

        self.video_list = QListWidget()
        self.video_list.setObjectName("VideoLibraryList")
        self.video_list.setAlternatingRowColors(True)
        self.video_list.setSelectionMode(QListWidget.ExtendedSelection)
        self.video_list.itemSelectionChanged.connect(self._update_video_library_controls)
        video_list_style = """
            QListWidget {
                background: rgba(13, 19, 25, 150);
                border: 1px solid rgba(210, 223, 234, 0.18);
                border-radius: 10px;
                color: #E8EEF3;
                padding: 6px;
                outline: none;
            }
            QListWidget::item {
                min-height: 34px;
                padding: 6px 10px;
                border-bottom: 1px solid rgba(210, 223, 234, 0.08);
            }
            QListWidget::item:alternate { background: rgba(255, 255, 255, 0.025); }
            QListWidget::item:selected {
                background: rgba(164, 184, 199, 0.22);
                color: #FFFFFF;
                border: 1px solid rgba(220, 232, 241, 0.30);
                border-radius: 6px;
            }
            QListWidget::item:hover { background: rgba(190, 207, 220, 0.10); }
        """
        self.video_list.setStyleSheet(video_list_style)
        self.video_list.itemDoubleClicked.connect(self._play_video_list_item)
        library_layout.addWidget(self.video_list, 1)
        self._video_library_panel = library_panel
        lists_row.addWidget(library_panel, 1)

        queue_panel = QFrame()
        queue_panel.setProperty("class", "GlassPanel")
        queue_layout = QVBoxLayout(queue_panel)
        queue_layout.setContentsMargins(10, 8, 10, 10)
        queue_layout.setSpacing(6)
        queue_actions = QHBoxLayout()
        self._video_queue_actions_layout = queue_actions
        queue_title = QLabel("ОЧЕРЕДЬ ПРОСМОТРА")
        queue_title.setStyleSheet("color: #C7D2DC; font-size: 10px; font-weight: 800; letter-spacing: 1px;")
        queue_actions.addWidget(queue_title)
        queue_actions.addStretch()
        add_video_folder_btn = QPushButton("＋ Папка сериала")
        add_video_folder_btn.setProperty("class", "NeonPrimary")
        add_video_folder_btn.setToolTip("Добавить все видео из папки и подпапок в очередь по порядку серий")
        add_video_folder_btn.clicked.connect(self.dialog_add_video_folder_to_queue)
        clear_video_queue_btn = QPushButton("Очистить")
        clear_video_queue_btn.setProperty("class", "GlassButton")
        clear_video_queue_btn.setToolTip("Очистить очередь просмотра, не удаляя файлы и медиатеку")
        clear_video_queue_btn.clicked.connect(self.clear_video_playlist)
        play_all_video_btn = QPushButton("▶ Играть всё")
        play_all_video_btn.setProperty("class", "GlassButton")
        play_all_video_btn.clicked.connect(self.play_all_video_playlist)
        queue_actions.addWidget(add_video_folder_btn)
        queue_actions.addWidget(clear_video_queue_btn)
        queue_actions.addWidget(play_all_video_btn)
        queue_layout.addLayout(queue_actions)

        self.video_queue_list = QListWidget()
        self.video_queue_list.setObjectName("VideoQueueList")
        self.video_queue_list.setAlternatingRowColors(True)
        self.video_queue_list.setSelectionMode(QListWidget.SingleSelection)
        self.video_queue_list.setStyleSheet(video_list_style)
        self.video_queue_list.itemDoubleClicked.connect(self._play_video_queue_item)
        queue_layout.addWidget(self.video_queue_list, 1)
        self._video_queue_panel = queue_panel
        lists_row.addWidget(queue_panel, 1)
        lay.addWidget(lists_container, 2)
        return page

    def _build_music_content_page(self) -> QWidget:
        page = QScrollArea()
        page.setObjectName("MusicPageScrollArea")
        page.setWidgetResizable(True)
        page.setFrameShape(QFrame.NoFrame)
        page.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        page.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        content = QWidget()
        content.setObjectName("MusicPageContent")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(2, 2, 2, 2)
        splitter = QSplitter(Qt.Horizontal)
        splitter.setObjectName("MusicPageSplitter")
        splitter.setChildrenCollapsible(False)
        self.music_splitter = splitter
        left = QFrame()
        left.setProperty("class", "GlassPanel")
        left.setMinimumWidth(340)
        left.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        ll = QVBoxLayout(left)

        self.music_title_lbl = QLabel("Выберите трек")
        self.music_title_lbl.setStyleSheet("font-size: 17px; font-weight: 800;")
        self.music_title_lbl.setWordWrap(True)
        self.music_title_lbl.setMinimumWidth(0)
        self.music_title_lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.music_artist_lbl = QLabel("KRAI PLAYER")
        self.music_artist_lbl.setStyleSheet("color: #C7D2DC;")
        self.music_artist_lbl.setWordWrap(True)
        self.music_artist_lbl.setMinimumWidth(0)
        ll.addWidget(self.music_title_lbl)
        ll.addWidget(self.music_artist_lbl)

        self.visualizer = NeonVisualizerWidget()
        self.visualizer.set_style(self.db.get_setting("visualizer_style", "metal"))
        self.visualizer.set_fullscreen_callback(self.toggle_visualizer_fullscreen)

        style_row = QHBoxLayout()
        style_row.setContentsMargins(0, 2, 0, 5)
        style_row.setSpacing(6)
        style_label = QLabel("ВИЗУАЛИЗАТОР")
        style_label.setStyleSheet("color: #AEBBC6; font-size: 9px; font-weight: 800; letter-spacing: 1px;")
        style_row.addWidget(style_label)
        style_row.addStretch()
        self._visualizer_style_selector = self._create_visualizer_style_selector()
        style_row.addWidget(self._visualizer_style_selector)

        # A visible, independent fullscreen entry point; double-click remains
        # available directly on the visualizer surface.
        self.visualizer_fullscreen_btn = QPushButton("⛶")
        self.visualizer_fullscreen_btn.setObjectName("VisualizerFullscreenButton")
        self.visualizer_fullscreen_btn.setFixedSize(30, 30)
        self.visualizer_fullscreen_btn.setCursor(Qt.PointingHandCursor)
        self.visualizer_fullscreen_btn.setToolTip("Открыть визуализатор на весь экран")
        self.visualizer_fullscreen_btn.setStyleSheet("""
            QPushButton#VisualizerFullscreenButton {
                color: #EAFBFF; background: rgba(25, 39, 51, 210);
                border: 1px solid #71899B; border-radius: 7px;
                font-size: 21px; font-weight: 600; padding: 0px;
            }
            QPushButton#VisualizerFullscreenButton:hover {
                color: #FFFFFF; background: rgba(40, 76, 96, 235);
                border-color: #20D9F3;
            }
            QPushButton#VisualizerFullscreenButton:pressed {
                background: rgba(15, 25, 34, 245);
            }
        """)
        self.visualizer_fullscreen_btn.clicked.connect(self.toggle_visualizer_fullscreen)
        style_row.addWidget(self.visualizer_fullscreen_btn)
        ll.addLayout(style_row)

        # Compact size control styled to match the player's neon sliders.
        size_row = QHBoxLayout()
        size_row.setContentsMargins(2, 0, 2, 4)
        size_row.setSpacing(8)
        size_label = QLabel("РАЗМЕР")
        size_label.setStyleSheet(
            "color: #AEBBC6; font-size: 9px; font-weight: 800; letter-spacing: 1px;"
        )
        size_row.addWidget(size_label)
        self.visualizer_size_slider = QSlider(Qt.Horizontal)
        self.visualizer_size_slider.setObjectName("VisualizerSizeSlider")
        self.visualizer_size_slider.setRange(116, 280)
        self.visualizer_size_slider.setFixedHeight(18)
        self.visualizer_size_slider.setCursor(Qt.PointingHandCursor)
        self.visualizer_size_slider.setToolTip("Изменить высоту визуализатора")
        self.visualizer_size_slider.setStyleSheet("""
            QSlider#VisualizerSizeSlider::groove:horizontal {
                height: 4px; background: #263545; border-radius: 2px;
            }
            QSlider#VisualizerSizeSlider::sub-page:horizontal {
                background: #20D9F3; border-radius: 2px;
            }
            QSlider#VisualizerSizeSlider::add-page:horizontal {
                background: #263545; border-radius: 2px;
            }
            QSlider#VisualizerSizeSlider::handle:horizontal {
                background: #EAFBFF; border: 2px solid #20D9F3;
                width: 12px; height: 12px; margin: -5px 0; border-radius: 7px;
            }
            QSlider#VisualizerSizeSlider::handle:horizontal:hover {
                background: #20D9F3; border-color: #FFFFFF;
            }
        """)
        self.visualizer_size_value = QLabel()
        self.visualizer_size_value.setMinimumWidth(38)
        self.visualizer_size_value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.visualizer_size_value.setStyleSheet(
            "color: #D8F8FF; font-size: 10px; font-weight: 700;"
        )
        size_row.addWidget(self.visualizer_size_slider, 1)
        size_row.addWidget(self.visualizer_size_value)
        ll.addLayout(size_row)
        saved_visualizer_height = int(self.db.get_setting("visualizer_height", "160") or 160)
        saved_visualizer_height = max(116, min(280, saved_visualizer_height))
        self.visualizer_size_slider.setValue(saved_visualizer_height)
        self.visualizer_size_slider.valueChanged.connect(self.set_visualizer_height)
        self.set_visualizer_height(saved_visualizer_height)

        # Keep the visualizer in a dedicated fixed-height host. The equalizer
        # lives below this host and can never paint over or intercept its clicks.
        self._visualizer_host = QFrame()
        self._visualizer_host.setObjectName("VisualizerHost")
        self._visualizer_host.setStyleSheet(
            "QFrame#VisualizerHost { background: transparent; border: none; }"
        )
        self._visualizer_layout = QVBoxLayout(self._visualizer_host)
        self._visualizer_layout.setContentsMargins(0, 0, 0, 0)
        self._visualizer_layout.setSpacing(0)
        self._visualizer_layout_index = 0
        self.visualizer.setParent(self._visualizer_host)
        self.visualizer.setFixedHeight(saved_visualizer_height)
        self._visualizer_layout.addWidget(self.visualizer)
        self._visualizer_host.setFixedHeight(saved_visualizer_height)
        ll.addWidget(self._visualizer_host, 0)
        self._sync_visualizer_style_buttons()

        eq_section = QVBoxLayout()
        eq_section.setSpacing(7)
        eq_title = QLabel("Эквалайзер (10 полос)")
        eq_title.setWordWrap(True)
        eq_title.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        eq_section.addWidget(eq_title)
        eq_top = QHBoxLayout()
        eq_top.setSpacing(6)
        self.eq_preset_combo = QComboBox()
        for name in list(EQ_PRESETS.keys()) + ["Custom"]:
            self.eq_preset_combo.addItem(name)
        self.eq_preset_combo.currentTextChanged.connect(self.on_eq_preset_changed)
        self.eq_preset_combo.setMinimumWidth(0)
        self.eq_preset_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        eq_top.addWidget(self.eq_preset_combo, 1)
        save_eq_preset_btn = QPushButton("Сохранить пресет")
        save_eq_preset_btn.clicked.connect(self.save_eq_preset)
        delete_eq_preset_btn = QPushButton("Удалить пресет")
        delete_eq_preset_btn.clicked.connect(self.delete_eq_preset)
        save_eq_preset_btn.setMinimumHeight(32)
        delete_eq_preset_btn.setMinimumHeight(32)
        save_eq_preset_btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        delete_eq_preset_btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        preset_actions = QHBoxLayout()
        preset_actions.setSpacing(6)
        preset_actions.addWidget(save_eq_preset_btn, 1)
        preset_actions.addWidget(delete_eq_preset_btn, 1)
        eq_section.addLayout(eq_top)
        eq_section.addLayout(preset_actions)
        ll.addLayout(eq_section)

        bands_row = QHBoxLayout()
        self.eq_sliders = []
        for i, fl in enumerate(["60", "170", "310", "600", "1K", "3K", "6K", "12K", "14K", "16K"]):
            col = QVBoxLayout()
            sl = QSlider(Qt.Vertical)
            sl.setRange(-150, 150)
            sl.setMinimumHeight(130)
            sl.valueChanged.connect(lambda val, idx=i: self.on_eq_slider_moved(idx, val / 10.0))
            col.addWidget(sl, 1, Qt.AlignHCenter)
            col.addWidget(QLabel(fl), 0, Qt.AlignHCenter)
            bands_row.addLayout(col, 1)
            self.eq_sliders.append(sl)
        ll.addLayout(bands_row)

        preamp_row = QHBoxLayout()
        preamp_row.addWidget(QLabel("Preamp"))
        self.eq_preamp_slider = QSlider(Qt.Horizontal)
        self.eq_preamp_slider.setRange(-200, 200)
        self.eq_preamp_slider.setSingleStep(1)
        self.eq_preamp_slider.setPageStep(10)
        self.eq_preamp_slider.valueChanged.connect(self.on_eq_preamp_moved)
        preamp_row.addWidget(self.eq_preamp_slider, 1)
        self.eq_preamp_value_label = QLabel("+0.0 dB")
        self.eq_preamp_value_label.setMinimumWidth(66)
        preamp_row.addWidget(self.eq_preamp_value_label)
        ll.addLayout(preamp_row)
        right = QFrame()
        right.setProperty("class", "GlassPanel")
        right.setMinimumWidth(260)
        right.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        rl = QVBoxLayout(right)
        music_actions = QHBoxLayout()
        music_actions.setSpacing(8)
        add_tracks_btn = QPushButton("＋ Добавить песни")
        add_tracks_btn.setProperty("class", "NeonPrimary")
        add_tracks_btn.clicked.connect(self.dialog_add_music_tracks)
        clear_playlist_btn = QPushButton("Очистить плейлист")
        clear_playlist_btn.setProperty("class", "GlassButton")
        clear_playlist_btn.setToolTip("Убрать все песни из списка, не удаляя файлы с диска")
        clear_playlist_btn.clicked.connect(self.clear_music_playlist)
        play_all = QPushButton("▶ Играть всё")
        play_all.setProperty("class", "GlassButton")
        play_all.clicked.connect(self.play_all_music)
        music_actions.addWidget(add_tracks_btn)
        music_actions.addWidget(clear_playlist_btn)
        music_actions.addStretch()
        music_actions.addWidget(play_all)
        rl.addLayout(music_actions)
        self.music_list = MusicPlaylistWidget()
        self.music_list.setItemDelegate(PlayingTrackIndicatorDelegate(self.music_list))
        # Keep three independent visual states:
        # playing row (set by _sync_music_list_current_track),
        # mouse-selected row (native QListWidget selection),
        # hover row (QSS :hover).
        self.music_list.setObjectName("MusicPlaylist")
        self.music_list.setSelectionMode(QListWidget.SingleSelection)
        self.music_list.setSelectionBehavior(QListWidget.SelectRows)
        self.music_list.setMouseTracking(True)
        self.music_list.setStyleSheet("""
            QListWidget#MusicPlaylist::item {
                color: #D7DEE8;
                /* Keep the item palette background visible for the playing-row marker. */
                border: 1px solid transparent;
                border-radius: 8px;
                padding: 9px 11px;
            }
            QListWidget#MusicPlaylist::item:hover {
                background: rgba(117, 151, 177, 0.22);
                border: 1px solid rgba(164, 193, 214, 0.30);
            }
            QListWidget#MusicPlaylist::item:selected {
                background: rgba(104, 132, 155, 0.58);
                border: 1px solid rgba(205, 220, 232, 0.68);
                color: #FFFFFF;
            }
        """)
        self.music_list.setIconSize(QSize(62, 62))
        self.music_list.setSpacing(4)
        self.music_list.itemDoubleClicked.connect(self.on_music_item_double_clicked)
        self.music_list.paths_dropped.connect(self.add_music_paths_to_playlist)
        self.music_list.setToolTip("Перетащите сюда аудиофайлы или папки с музыкой")
        rl.addWidget(self.music_list, 1)
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([430, 650])
        lay.addWidget(splitter, 1)
        page.setWidget(content)
        self._music_page_content = content
        return page

    def _build_music_page(self) -> QWidget:
        """Keep local music and saved playlists inside the single Music tab."""
        tabs = QTabWidget()
        tabs.setObjectName("MusicLibraryTabs")
        tabs.setDocumentMode(True)
        tabs.addTab(self._build_music_content_page(), "Музыкальная библиотека")
        tabs.addTab(self._build_playlists_page(), "Плейлисты")
        return tabs

    def _build_playlists_page(self) -> QWidget:
        page = QWidget()
        lay = QHBoxLayout(page)
        left = QFrame()
        left.setProperty("class", "GlassPanel")
        left.setMinimumWidth(190)
        left.setMaximumWidth(320)
        left.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        ll = QVBoxLayout(left)
        b_new = QPushButton("+ Создать плейлист")
        b_new.setProperty("class", "NeonPrimary")
        b_new.clicked.connect(self.dialog_create_playlist)
        ll.addWidget(b_new)
        self.playlists_list = QListWidget()
        self.playlists_list.currentItemChanged.connect(self.on_playlist_selected)
        ll.addWidget(self.playlists_list, 1)
        b_del = QPushButton("Удалить плейлист")
        b_del.setProperty("class", "NeonSecondary")
        b_del.clicked.connect(self.delete_selected_playlist)
        ll.addWidget(b_del)
        lay.addWidget(left, 1)

        right = QFrame()
        right.setProperty("class", "GlassPanel")
        right.setMinimumWidth(240)
        rl = QVBoxLayout(right)
        self.pl_title_lbl = QLabel("Выберите плейлист")
        rl.addWidget(self.pl_title_lbl)
        self.playlist_tracks_list = QListWidget()
        self.playlist_tracks_list.itemDoubleClicked.connect(self.on_playlist_track_double_clicked)
        rl.addWidget(self.playlist_tracks_list, 1)
        lay.addWidget(right, 3)
        return page

    def _build_online_search_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(12)

        search_row = QHBoxLayout()
        self.online_search_input = QLineEdit()
        self.online_search_input.setPlaceholderText("Название композиции или исполнитель…")
        self.online_search_input.returnPressed.connect(self.start_online_search)
        search_row.addWidget(self.online_search_input, 1)

        self.online_provider_combo = QComboBox()
        self.online_provider_combo.addItem("Все источники", "all")
        for provider_name, provider in self.online_providers.items():
            display_name = _online_provider_status_label(provider_name, provider)
            self.online_provider_combo.addItem(display_name, provider_name)
        self.online_provider_combo.setMinimumWidth(110)
        self.online_provider_combo.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        search_row.addWidget(self.online_provider_combo)

        self.online_search_button = QPushButton("Найти")
        self.online_search_button.setProperty("class", "NeonPrimary")
        self.online_search_button.clicked.connect(self.start_online_search)
        search_row.addWidget(self.online_search_button)
        self.online_cancel_button = QPushButton("Отмена")
        self.online_cancel_button.setProperty("class", "GlassButton")
        self.online_cancel_button.setEnabled(False)
        self.online_cancel_button.clicked.connect(self.cancel_online_search)
        search_row.addWidget(self.online_cancel_button)
        layout.addLayout(search_row)

        # Provider-backed search facets: Audius and Jamendo expose native
        # genre/mood filters. Unsupported catalogues are skipped, not searched
        # broadly and then mislabeled as filtered results.
        filter_row = QHBoxLayout()
        self.online_search_field_combo = QComboBox()
        self.online_search_field_combo.setObjectName("OnlineSearchField")
        self.online_search_field_combo.addItem("Название и исполнитель", "any")
        self.online_search_field_combo.addItem("Только исполнитель", "artist")
        self.online_search_field_combo.addItem("Только название", "title")
        filter_row.addWidget(self.online_search_field_combo, 1)

        self.online_genre_combo = QComboBox()
        self.online_genre_combo.setObjectName("OnlineGenreFilter")
        self.online_genre_combo.addItem("Все жанры", "")
        for genre_name in genre_names(self.custom_music_genres):
            self.online_genre_combo.addItem(genre_name, genre_name)
        filter_row.addWidget(self.online_genre_combo, 1)

        self.online_mood_combo = QComboBox()
        self.online_mood_combo.setObjectName("OnlineMoodFilter")
        self.online_mood_combo.addItem("Любое настроение", "")
        for mood_name in MOOD_TAGS:
            self.online_mood_combo.addItem(mood_name, mood_name)
        filter_row.addWidget(self.online_mood_combo, 1)
        layout.addLayout(filter_row)

        self.online_status_lbl = QLabel(
            "Показываются только разрешённые API-потоки. Полученная ссылка ещё не "
            "подтверждает доступность — проверка выполняется при запуске композиции. "
            "Jamendo требует client_id; SoundCloud отключён без отдельного письменного "
            "разрешения на агрегированное воспроизведение."
        )
        self.online_status_lbl.setWordWrap(True)
        self.online_status_lbl.setStyleSheet("color: #AEBBC6; font-size: 11px;")
        layout.addWidget(self.online_status_lbl)

        self.online_results_list = QListWidget()
        self.online_results_list.setIconSize(QSize(56, 56))
        self.online_results_list.itemDoubleClicked.connect(
            lambda _item: self.play_selected_online_track()
        )
        self.online_results_list.currentItemChanged.connect(
            lambda _current, _previous: self._on_online_selection_changed()
        )
        layout.addWidget(self.online_results_list, 1)

        self.online_attribution_lbl = QLabel("")
        self.online_attribution_lbl.setWordWrap(True)
        self.online_attribution_lbl.setStyleSheet("color: #AEBBC6; font-size: 10px;")
        layout.addWidget(self.online_attribution_lbl)

        actions = QHBoxLayout()
        self.online_play_button = QPushButton("▶ Воспроизвести")
        self.online_play_button.setEnabled(False)
        self.online_play_button.clicked.connect(self.play_selected_online_track)
        self.online_queue_button = QPushButton("+ В очередь")
        self.online_queue_button.setEnabled(False)
        self.online_queue_button.clicked.connect(self.queue_selected_online_track)
        self.online_source_button = QPushButton("Источник и лицензия")
        self.online_source_button.setEnabled(False)
        self.online_source_button.clicked.connect(self.open_online_source)
        self.online_next_page_button = QPushButton("Следующая страница")
        self.online_next_page_button.setProperty("class", "GlassButton")
        self.online_next_page_button.setEnabled(False)
        self.online_next_page_button.clicked.connect(self.load_next_online_page)
        actions.addWidget(self.online_play_button)
        actions.addWidget(self.online_queue_button)
        actions.addWidget(self.online_source_button)
        actions.addWidget(self.online_next_page_button)
        actions.addStretch()
        layout.addLayout(actions)
        self._online_page = page
        return page

    def _build_radio_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("OnlineRadioPage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(12)
        heading = QVBoxLayout()
        heading.setSpacing(2)
        title = QLabel("Онлайн-радио")
        title.setObjectName("RadioPageTitle")
        subtitle = QLabel(
            "Radio Browser · поиск по названию, стране, региону, языку и жанрам"
        )
        subtitle.setObjectName("RadioPageSubtitle")
        subtitle.setWordWrap(True)
        heading.addWidget(title)
        heading.addWidget(subtitle)
        header.addLayout(heading, 1)

        self.radio_check_button = QPushButton("Проверить каталог")
        self.radio_check_button.setObjectName("RadioCheckButton")
        self.radio_check_button.setProperty("class", "NeonSecondary")
        self.radio_check_button.setIcon(make_premium_icon("refresh"))
        self.radio_check_button.setIconSize(QSize(18, 18))
        self.radio_check_button.setToolTip(
            "Проверить соединение с каталогом Radio Browser"
        )
        self.radio_check_button.clicked.connect(self.check_radio_connection)
        header.addWidget(self.radio_check_button)
        layout.addLayout(header)

        self.radio_tabs = QTabWidget()
        self.radio_tabs.setObjectName("RadioLibraryTabs")
        self.radio_tabs.setDocumentMode(True)
        self.radio_tabs.setUsesScrollButtons(True)
        self.radio_tabs.setElideMode(Qt.ElideRight)

        search_page = QWidget()
        search_layout = QVBoxLayout(search_page)
        search_layout.setContentsMargins(10, 10, 10, 10)
        search_layout.setSpacing(10)
        filters = QGridLayout()
        filters.setContentsMargins(0, 0, 0, 0)
        filters.setHorizontalSpacing(10)
        filters.setVerticalSpacing(8)

        self.radio_search_input = QLineEdit()
        self.radio_search_input.setObjectName("RadioNameSearch")
        self.radio_search_input.setPlaceholderText("Название радиостанции…")
        self.radio_search_input.returnPressed.connect(self.start_radio_search)
        self.radio_country_input = QLineEdit()
        self.radio_country_input.setObjectName("RadioCountrySearch")
        self.radio_country_input.setPlaceholderText("Страна (например, Norway)")
        self.radio_language_input = QLineEdit()
        self.radio_language_input.setObjectName("RadioLanguageSearch")
        self.radio_language_input.setPlaceholderText("Язык")
        self.radio_city_input = QLineEdit()
        self.radio_city_input.setObjectName("RadioCitySearch")
        self.radio_city_input.setPlaceholderText("Город / регион")
        self.radio_tag_input = QLineEdit()
        self.radio_tag_input.setObjectName("RadioTagSearch")
        self.radio_tag_input.setPlaceholderText("Жанр / тег (jazz, rock)")
        for field in (
            self.radio_search_input,
            self.radio_country_input,
            self.radio_language_input,
            self.radio_city_input,
            self.radio_tag_input,
        ):
            field.setClearButtonEnabled(True)
            field.setMinimumHeight(40)
        filters.addWidget(self.radio_search_input, 0, 0, 1, 2)
        filters.addWidget(self.radio_country_input, 1, 0)
        filters.addWidget(self.radio_language_input, 1, 1)
        filters.addWidget(self.radio_city_input, 2, 0)
        filters.addWidget(self.radio_tag_input, 2, 1)

        self.radio_search_button = QPushButton("Найти станции")
        self.radio_search_button.setObjectName("RadioSearchButton")
        self.radio_search_button.setProperty("class", "NeonPrimary")
        self.radio_search_button.setIcon(make_premium_icon("search", "#172029"))
        self.radio_search_button.setIconSize(QSize(18, 18))
        self.radio_search_button.setMinimumHeight(40)
        self.radio_search_button.clicked.connect(self.start_radio_search)
        filters.addWidget(self.radio_search_button, 3, 0, 1, 2)
        filters.setColumnStretch(0, 1)
        filters.setColumnStretch(1, 1)
        search_layout.addLayout(filters)

        self.radio_results_list = QListWidget()
        self.radio_results_list.setObjectName("RadioStationResults")
        self.radio_results_list.setIconSize(QSize(40, 40))
        self.radio_results_list.setWordWrap(True)
        self.radio_results_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.radio_results_list.setSpacing(4)
        self.radio_results_list.itemDoubleClicked.connect(
            lambda _item: self.play_selected_radio_station()
        )
        self.radio_results_list.currentItemChanged.connect(
            lambda _current, _previous: self._on_radio_selection_changed()
        )
        search_layout.addWidget(self.radio_results_list, 1)
        self.radio_tabs.addTab(search_page, "Поиск")

        favorites_page = QWidget()
        favorites_layout = QVBoxLayout(favorites_page)
        favorites_layout.setContentsMargins(10, 10, 10, 10)
        self.radio_favorites_list = QListWidget()
        self.radio_favorites_list.setObjectName("RadioFavoritesList")
        self.radio_favorites_list.setIconSize(QSize(40, 40))
        self.radio_favorites_list.setWordWrap(True)
        self.radio_favorites_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.radio_favorites_list.setSpacing(4)
        self.radio_favorites_list.currentItemChanged.connect(
            lambda _current, _previous: self._on_radio_selection_changed()
        )
        self.radio_favorites_list.itemDoubleClicked.connect(
            self._play_radio_library_item
        )
        favorites_layout.addWidget(self.radio_favorites_list, 1)
        self.radio_tabs.addTab(favorites_page, "Избранное")

        history_page = QWidget()
        history_layout = QVBoxLayout(history_page)
        history_layout.setContentsMargins(10, 10, 10, 10)
        history_heading = QHBoxLayout()
        history_title = QLabel("Недавно прослушанные")
        history_title.setObjectName("RadioLibrarySectionTitle")
        history_heading.addWidget(history_title, 1)
        self.radio_clear_history_button = QPushButton("Очистить")
        self.radio_clear_history_button.setObjectName("RadioClearHistoryButton")
        self.radio_clear_history_button.setProperty("class", "NeonSecondary")
        self.radio_clear_history_button.setIcon(make_premium_icon("trash"))
        self.radio_clear_history_button.setIconSize(QSize(18, 18))
        self.radio_clear_history_button.setToolTip(
            "Очистить историю прослушивания"
        )
        self.radio_clear_history_button.setEnabled(False)
        self.radio_clear_history_button.clicked.connect(self.clear_radio_history)
        history_heading.addWidget(self.radio_clear_history_button)
        history_layout.addLayout(history_heading)

        self.radio_history_list = QListWidget()
        self.radio_history_list.setObjectName("RadioHistoryList")
        self.radio_history_list.setIconSize(QSize(40, 40))
        self.radio_history_list.setWordWrap(True)
        self.radio_history_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.radio_history_list.setSpacing(4)
        self.radio_history_list.currentItemChanged.connect(
            lambda _current, _previous: self._on_radio_selection_changed()
        )
        self.radio_history_list.itemDoubleClicked.connect(
            self._play_radio_library_item
        )
        history_layout.addWidget(self.radio_history_list, 1)
        self.radio_tabs.addTab(history_page, "История")
        self.radio_tabs.currentChanged.connect(
            lambda _index: self._on_radio_selection_changed()
        )
        layout.addWidget(self.radio_tabs, 1)

        self.radio_now_playing_lbl = QLabel(
            "Сейчас играет: ожидаем подключения к станции"
        )
        self.radio_now_playing_lbl.setObjectName("RadioNowPlaying")
        self.radio_now_playing_lbl.setProperty("playing", False)
        self.radio_now_playing_lbl.setWordWrap(True)
        self.radio_details_lbl = QLabel("Выберите радиостанцию")
        self.radio_details_lbl.setObjectName("RadioDetailsLabel")
        self.radio_details_lbl.setWordWrap(True)
        self.radio_status_lbl = QLabel(
            "Каталог Radio Browser. Доступность по каталогу не гарантирует "
            "непрерывность вещания."
        )
        self.radio_status_lbl.setObjectName("RadioStatusLabel")
        self.radio_status_lbl.setWordWrap(True)
        layout.addWidget(self.radio_now_playing_lbl)
        layout.addWidget(self.radio_details_lbl)
        layout.addWidget(self.radio_status_lbl)

        actions = QHBoxLayout()
        actions.setSpacing(9)
        self.radio_play_button = QPushButton("Слушать")
        self.radio_play_button.setObjectName("RadioPlayButton")
        self.radio_play_button.setProperty("class", "NeonPrimary")
        self.radio_play_button.setIcon(make_premium_icon("play", "#172029"))
        self.radio_play_button.setIconSize(QSize(18, 18))
        self.radio_play_button.setEnabled(False)
        self.radio_play_button.clicked.connect(self.play_selected_radio_station)

        self.radio_favorite_button = QPushButton("В избранное")
        self.radio_favorite_button.setObjectName("RadioFavoriteButton")
        self.radio_favorite_button.setProperty("class", "NeonSecondary")
        self.radio_favorite_button.setIcon(make_premium_icon("favorite"))
        self.radio_favorite_button.setIconSize(QSize(18, 18))
        self.radio_favorite_button.setEnabled(False)
        self.radio_favorite_button.clicked.connect(self.toggle_radio_favorite)

        self.radio_remove_favorite_button = QPushButton("Убрать")
        self.radio_remove_favorite_button.setObjectName("RadioRemoveFavoriteButton")
        self.radio_remove_favorite_button.setProperty("class", "NeonSecondary")
        self.radio_remove_favorite_button.setIcon(make_premium_icon("trash"))
        self.radio_remove_favorite_button.setIconSize(QSize(18, 18))
        self.radio_remove_favorite_button.setEnabled(False)
        self.radio_remove_favorite_button.setVisible(False)
        self.radio_remove_favorite_button.setToolTip(
            "Убрать станцию из избранного"
        )
        self.radio_remove_favorite_button.clicked.connect(
            self.remove_selected_radio_favorite
        )

        self.radio_open_button = QPushButton("Сайт станции")
        self.radio_open_button.setObjectName("RadioOpenButton")
        self.radio_open_button.setProperty("class", "NeonSecondary")
        self.radio_open_button.setIcon(make_premium_icon("external-link"))
        self.radio_open_button.setIconSize(QSize(18, 18))
        self.radio_open_button.setEnabled(False)
        self.radio_open_button.clicked.connect(self.open_selected_radio_homepage)

        self.radio_stop_button = QPushButton("Стоп")
        self.radio_stop_button.setObjectName("RadioStopButton")
        self.radio_stop_button.setProperty("class", "NeonSecondary")
        self.radio_stop_button.setIcon(make_premium_icon("stop"))
        self.radio_stop_button.setIconSize(QSize(18, 18))
        self.radio_stop_button.setToolTip("Остановить текущую радиостанцию")
        self.radio_stop_button.setEnabled(False)
        self.radio_stop_button.clicked.connect(
            lambda: self.handle_media_key("stop")
        )

        for button in (
            self.radio_play_button,
            self.radio_favorite_button,
            self.radio_remove_favorite_button,
            self.radio_open_button,
            self.radio_stop_button,
        ):
            button.setMinimumHeight(40)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            actions.addWidget(button, 1)
        layout.addLayout(actions)

        self._refresh_radio_library_lists()
        self._on_radio_selection_changed()
        return page

    def _build_iptv_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("IPTVPage")
        self._iptv_page = page
        layout = QVBoxLayout(page)
        self._iptv_page_layout = layout
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.iptv_video_surface = IPTVVideoSurface()
        self.iptv_video_surface.setObjectName("IPTVVideoSurface")
        self.iptv_video_surface.double_clicked.connect(self.toggle_fullscreen)
        self.iptv_video_surface.setMinimumHeight(220)
        self.iptv_video_surface.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.iptv_video_surface.setStyleSheet("background:#000; border:1px solid rgba(210,223,234,.3); border-radius:12px;")
        layout.addWidget(self.iptv_video_surface, 3)

        source = QHBoxLayout()
        self.iptv_playlist_url = QLineEdit()
        self.iptv_playlist_url.setPlaceholderText("URL M3U/M3U8")
        self.iptv_playlist_url.setText("https://iptv-org.github.io/iptv/countries/ru.m3u")
        source.addWidget(self.iptv_playlist_url, 1)
        self.iptv_ru_catalog_button = QPushButton("Каталог RU")
        self.iptv_ru_catalog_button.setToolTip("Публичный community-каталог; права на каждую трансляцию проверяются отдельно.")
        self.iptv_ru_catalog_button.clicked.connect(self.load_iptv_russian_catalog)
        source.addWidget(self.iptv_ru_catalog_button)
        self.iptv_rus_catalog_button = QPushButton("Русский")
        self.iptv_rus_catalog_button.clicked.connect(self.load_iptv_russian_language_catalog)
        source.addWidget(self.iptv_rus_catalog_button)
        self.iptv_load_url_button = QPushButton("Загрузить плейлист")
        self.iptv_load_url_button.clicked.connect(self.load_iptv_playlist_url)
        source.addWidget(self.iptv_load_url_button)
        self.iptv_load_file_button = QPushButton("Открыть M3U")
        self.iptv_load_file_button.clicked.connect(self.load_iptv_playlist_file)
        source.addWidget(self.iptv_load_file_button)

        epg = QHBoxLayout()
        self.iptv_epg_url = QLineEdit()
        self.iptv_epg_url.setPlaceholderText("URL XMLTV EPG")
        epg.addWidget(self.iptv_epg_url, 1)
        self.iptv_load_epg_url_button = QPushButton("Загрузить EPG")
        self.iptv_load_epg_url_button.clicked.connect(self.load_iptv_epg_url)
        epg.addWidget(self.iptv_load_epg_url_button)
        self.iptv_load_epg_file_button = QPushButton("Открыть XMLTV")
        self.iptv_load_epg_file_button.clicked.connect(self.load_iptv_epg_file)
        epg.addWidget(self.iptv_load_epg_file_button)

        filters = QHBoxLayout()
        self.iptv_search_input = QLineEdit()
        self.iptv_search_input.setPlaceholderText("Поиск канала, страны, языка, категории…")
        self.iptv_search_input.textChanged.connect(self._refresh_iptv_lists)
        filters.addWidget(self.iptv_search_input, 1)
        self.iptv_group_combo = QComboBox()
        self.iptv_group_combo.addItem("Все категории", "")
        self.iptv_group_combo.currentIndexChanged.connect(self._refresh_iptv_lists)
        filters.addWidget(self.iptv_group_combo)
        self.iptv_country_combo = QComboBox()
        self.iptv_country_combo.addItem("Все страны", "")
        self.iptv_country_combo.currentIndexChanged.connect(self._refresh_iptv_lists)
        filters.addWidget(self.iptv_country_combo)
        self.iptv_language_combo = QComboBox()
        self.iptv_language_combo.addItem("Все языки", "")
        self.iptv_language_combo.currentIndexChanged.connect(self._refresh_iptv_lists)
        filters.addWidget(self.iptv_language_combo)

        self.iptv_tabs = QTabWidget()

        # 1. Television: live channel list alongside the shared LibVLC surface.
        self.iptv_channel_list = QListWidget()
        self.iptv_channel_list.setObjectName("IPTVChannelList")
        self.iptv_channel_list.setIconSize(QSize(48, 48))
        self.iptv_channel_list.itemDoubleClicked.connect(lambda _item: self.play_selected_iptv_channel())
        self.iptv_channel_list.currentItemChanged.connect(lambda _c, _p: self._on_iptv_selection_changed())
        self.iptv_tabs.addTab(self.iptv_channel_list, "Телевидение")

        # 2. All imported channels, independent of the current search/filter.
        all_channels_page = QWidget()
        all_channels_layout = QVBoxLayout(all_channels_page)
        self.iptv_all_channels_list = QListWidget()
        self.iptv_all_channels_list.setObjectName("IPTVAllChannelsList")
        self.iptv_all_channels_list.itemDoubleClicked.connect(self._play_iptv_library_item)
        self.iptv_all_channels_list.currentItemChanged.connect(lambda _c, _p: self._on_iptv_selection_changed())
        all_channels_layout.addWidget(self.iptv_all_channels_list)
        self.iptv_tabs.addTab(all_channels_page, "Все каналы")

        # 3. Search and its filters are a dedicated working view.
        search_page = QWidget()
        search_layout = QVBoxLayout(search_page)
        search_layout.addLayout(filters)
        self.iptv_search_results_list = QListWidget()
        self.iptv_search_results_list.setObjectName("IPTVSearchResultsList")
        self.iptv_search_results_list.itemDoubleClicked.connect(self._play_iptv_library_item)
        self.iptv_search_results_list.currentItemChanged.connect(lambda _c, _p: self._on_iptv_selection_changed())
        search_layout.addWidget(self.iptv_search_results_list, 1)
        self.iptv_tabs.addTab(search_page, "Поиск")

        # 4. Category browser. Double-clicking a category applies the real search filter.
        categories_page = QWidget()
        categories_layout = QVBoxLayout(categories_page)
        self.iptv_categories_list = QListWidget()
        self.iptv_categories_list.setObjectName("IPTVCategoriesList")
        self.iptv_categories_list.itemDoubleClicked.connect(self._select_iptv_category_item)
        categories_layout.addWidget(self.iptv_categories_list)
        self.iptv_tabs.addTab(categories_page, "Категории")

        # 5. Favorites.
        self.iptv_favorites_list = QListWidget()
        self.iptv_favorites_list.setObjectName("IPTVFavoritesList")
        self.iptv_favorites_list.setIconSize(QSize(48, 48))
        self.iptv_favorites_list.itemDoubleClicked.connect(self._play_iptv_library_item)
        self.iptv_favorites_list.currentItemChanged.connect(lambda _c, _p: self._on_iptv_selection_changed())
        self.iptv_tabs.addTab(self.iptv_favorites_list, "Избранное")

        # 6. Viewing history.
        self.iptv_history_list = QListWidget()
        self.iptv_history_list.setObjectName("IPTVHistoryList")
        self.iptv_history_list.setIconSize(QSize(48, 48))
        self.iptv_history_list.itemDoubleClicked.connect(self._play_iptv_library_item)
        self.iptv_history_list.currentItemChanged.connect(lambda _c, _p: self._on_iptv_selection_changed())
        self.iptv_tabs.addTab(self.iptv_history_list, "История просмотра")

        # 7. EPG/XMLTV.
        epg_page = QWidget()
        epg_layout = QVBoxLayout(epg_page)
        epg_layout.addLayout(epg)
        self.iptv_epg_search = QLineEdit()
        self.iptv_epg_search.setPlaceholderText("Поиск передачи в программе выбранного канала…")
        self.iptv_epg_search.textChanged.connect(self._refresh_iptv_epg_list)
        epg_layout.addWidget(self.iptv_epg_search)
        self.iptv_epg_list = QListWidget()
        self.iptv_epg_list.setObjectName("IPTVEPGList")
        epg_layout.addWidget(self.iptv_epg_list, 1)
        self.iptv_tabs.addTab(epg_page, "EPG")

        # 8. Country browser. A country selection opens the Search view with a country filter.
        countries_page = QWidget()
        countries_layout = QVBoxLayout(countries_page)
        self.iptv_countries_list = QListWidget()
        self.iptv_countries_list.setObjectName("IPTVCountriesList")
        self.iptv_countries_list.itemDoubleClicked.connect(self._select_iptv_country_item)
        countries_layout.addWidget(self.iptv_countries_list)
        self.iptv_tabs.addTab(countries_page, "Страны")

        # 9. User IPTV playlists and their complete CRUD/update controls.
        playlists_page = QWidget()
        playlists_layout = QVBoxLayout(playlists_page)
        playlists_layout.addLayout(source)
        self.iptv_sources_list = QListWidget()
        self.iptv_sources_list.setObjectName("IPTVSourcesList")
        playlists_layout.addWidget(self.iptv_sources_list, 1)
        source_actions = QHBoxLayout()
        add_source_button = QPushButton("Добавить источник")
        add_source_button.clicked.connect(self.add_iptv_source)
        rename_source_button = QPushButton("Переименовать")
        rename_source_button.clicked.connect(self.rename_iptv_source)
        load_source_button = QPushButton("Обновить / загрузить")
        load_source_button.clicked.connect(self.load_selected_iptv_source)
        toggle_source_button = QPushButton("Вкл / выкл")
        toggle_source_button.clicked.connect(self.toggle_selected_iptv_source)
        priority_up_button = QPushButton("Приоритет ↑")
        priority_up_button.clicked.connect(lambda: self.move_selected_iptv_source(-1))
        priority_down_button = QPushButton("Приоритет ↓")
        priority_down_button.clicked.connect(lambda: self.move_selected_iptv_source(1))
        confirm_rights_button = QPushButton("Подтвердить права")
        confirm_rights_button.clicked.connect(self.confirm_iptv_source_rights)
        remove_source_button = QPushButton("Удалить")
        remove_source_button.clicked.connect(self.remove_iptv_source)
        export_playlist_button = QPushButton("Экспорт M3U")
        export_playlist_button.clicked.connect(self.export_iptv_playlist)
        for button in (add_source_button, rename_source_button, load_source_button, toggle_source_button,
                       priority_up_button, priority_down_button, confirm_rights_button, remove_source_button,
                       export_playlist_button):
            source_actions.addWidget(button)
        playlists_layout.addLayout(source_actions)
        playlists_note = QLabel(
            "Локальные и сетевые M3U/M3U8 сохраняются отдельно. Обновление каталога не удаляет "
            "пользовательские источники; изменившиеся URL требуют повторного подтверждения прав."
        )
        playlists_note.setWordWrap(True)
        playlists_layout.addWidget(playlists_note)
        self.iptv_tabs.addTab(playlists_page, "IPTV-плейлисты")

        # 10. Channel sources: read-only overview, with a shortcut to playlist management.
        channel_sources_page = QWidget()
        channel_sources_layout = QVBoxLayout(channel_sources_page)
        self.iptv_sources_summary_lbl = QLabel("Источники каналов не добавлены.")
        self.iptv_sources_summary_lbl.setWordWrap(True)
        channel_sources_layout.addWidget(self.iptv_sources_summary_lbl)
        self.iptv_source_channels_list = QListWidget()
        self.iptv_source_channels_list.setObjectName("IPTVChannelSourcesList")
        self.iptv_source_channels_list.itemDoubleClicked.connect(self._open_iptv_source_in_playlist_manager)
        channel_sources_layout.addWidget(self.iptv_source_channels_list, 1)
        source_manager_button = QPushButton("Управление плейлистами и источниками")
        source_manager_button.clicked.connect(lambda: self.iptv_tabs.setCurrentIndex(8))
        channel_sources_layout.addWidget(source_manager_button)
        self.iptv_tabs.addTab(channel_sources_page, "Источники каналов")

        # 11. Availability diagnostics. Starting a test opens the selected channel in the
        # same LibVLC player; the visible status is updated only by real runtime evidence.
        availability_page = QWidget()
        availability_layout = QVBoxLayout(availability_page)
        availability_note = QLabel(
            "Проверка запускает выбранный поток через текущий LibVLC и ждёт фактических "
            "доказательств воспроизведения. Запись в каталоге или HTTP 200 не означает «Работает»."
        )
        availability_note.setWordWrap(True)
        availability_layout.addWidget(availability_note)
        self.iptv_availability_list = QListWidget()
        self.iptv_availability_list.setObjectName("IPTVAvailabilityList")
        self.iptv_availability_list.itemDoubleClicked.connect(self._play_iptv_library_item)
        self.iptv_availability_list.currentItemChanged.connect(lambda _c, _p: self._on_iptv_selection_changed())
        availability_layout.addWidget(self.iptv_availability_list, 1)
        availability_actions = QHBoxLayout()
        check_availability_button = QPushButton("Проверить выбранный канал")
        check_availability_button.clicked.connect(
            lambda: self._play_iptv_library_item(self.iptv_availability_list.currentItem())
        )
        refresh_availability_button = QPushButton("Обновить статусы")
        refresh_availability_button.clicked.connect(self._refresh_iptv_lists)
        availability_actions.addWidget(check_availability_button)
        availability_actions.addWidget(refresh_availability_button)
        availability_layout.addLayout(availability_actions)
        self.iptv_tabs.addTab(availability_page, "Проверка доступности")

        # 12. IPTV-only settings; the general application settings remain in the sixth main tab.
        settings_page = QWidget()
        settings_layout = QVBoxLayout(settings_page)
        settings_layout.addWidget(QLabel("Настройки IPTV"))
        self.iptv_auto_start_checkbox = QCheckBox("Автоматически запускать последний канал при старте")
        self.iptv_auto_start_checkbox.setChecked(self.db.get_setting("iptv_auto_start_last", "0") == "1")
        self.iptv_auto_start_checkbox.toggled.connect(self._on_iptv_auto_start_changed)
        settings_layout.addWidget(self.iptv_auto_start_checkbox)
        self.iptv_remember_last_checkbox = QCheckBox("Запоминать последний успешно запущенный канал")
        self.iptv_remember_last_checkbox.setChecked(self.db.get_setting("iptv_remember_last", "1") == "1")
        self.iptv_remember_last_checkbox.toggled.connect(
            lambda value: self.db.set_setting("iptv_remember_last", "1" if value else "0")
        )
        settings_layout.addWidget(self.iptv_remember_last_checkbox)
        self.iptv_auto_reconnect_checkbox = QCheckBox("Автопереподключение при временных сетевых ошибках")
        self.iptv_auto_reconnect_checkbox.setChecked(self.db.get_setting("iptv_auto_reconnect", "1") == "1")
        self.iptv_auto_reconnect_checkbox.toggled.connect(
            lambda value: self.db.set_setting("iptv_auto_reconnect", "1" if value else "0")
        )
        settings_layout.addWidget(self.iptv_auto_reconnect_checkbox)
        settings_layout.addWidget(QLabel("Сетевой буфер LibVLC"))
        self.iptv_buffer_slider = QSlider(Qt.Horizontal)
        self.iptv_buffer_slider.setRange(500, 5000)
        self.iptv_buffer_slider.setSingleStep(250)
        self.iptv_buffer_slider.setPageStep(500)
        try:
            buffer_value = int(self.db.get_setting("iptv_network_caching_ms", "1500") or 1500)
        except (TypeError, ValueError):
            buffer_value = 1500
        self.iptv_buffer_slider.setValue(max(500, min(5000, buffer_value)))
        self.iptv_buffer_value_lbl = QLabel(f"{self.iptv_buffer_slider.value()} мс")
        self.iptv_buffer_slider.valueChanged.connect(self._on_iptv_buffer_changed)
        settings_layout.addWidget(self.iptv_buffer_slider)
        settings_layout.addWidget(self.iptv_buffer_value_lbl)

        settings_layout.addWidget(QLabel("Аудиодорожка IPTV"))
        self.iptv_audio_track_combo = QComboBox()
        self.iptv_audio_track_combo.setObjectName("IPTVAudioTrackCombo")
        self.iptv_audio_track_combo.addItem("Дорожки не загружены", None)
        self.iptv_audio_track_combo.currentIndexChanged.connect(self._on_iptv_audio_track_changed)
        settings_layout.addWidget(self.iptv_audio_track_combo)
        settings_layout.addWidget(QLabel("Субтитры IPTV"))
        self.iptv_subtitle_track_combo = QComboBox()
        self.iptv_subtitle_track_combo.setObjectName("IPTVSubtitleTrackCombo")
        self.iptv_subtitle_track_combo.addItem("Выключены", -1)
        self.iptv_subtitle_track_combo.currentIndexChanged.connect(self._on_iptv_subtitle_track_changed)
        settings_layout.addWidget(self.iptv_subtitle_track_combo)
        load_iptv_subtitle_button = QPushButton("Загрузить файл субтитров SRT / ASS…")
        load_iptv_subtitle_button.clicked.connect(self.dialog_load_subtitle)
        settings_layout.addWidget(load_iptv_subtitle_button)

        settings_layout.addWidget(QLabel("Обновление EPG"))
        self.iptv_epg_refresh_combo = QComboBox()
        self.iptv_epg_refresh_combo.addItem("Вручную", 0)
        self.iptv_epg_refresh_combo.addItem("Каждые 30 минут", 30)
        self.iptv_epg_refresh_combo.addItem("Каждые 60 минут", 60)
        self.iptv_epg_refresh_combo.addItem("Каждые 6 часов", 360)
        saved_epg_interval = int(self.db.get_setting("iptv_epg_refresh_minutes", "60") or 60)
        epg_index = self.iptv_epg_refresh_combo.findData(saved_epg_interval)
        self.iptv_epg_refresh_combo.setCurrentIndex(epg_index if epg_index >= 0 else 2)
        self.iptv_epg_refresh_combo.currentIndexChanged.connect(self._on_iptv_epg_interval_changed)
        settings_layout.addWidget(self.iptv_epg_refresh_combo)
        settings_layout.addWidget(QLabel("Часовой пояс телепрограммы"))
        self.iptv_timezone_combo = QComboBox()
        self.iptv_timezone_combo.addItem("Местный часовой пояс Windows", "local")
        self.iptv_timezone_combo.addItem("UTC", "utc")
        saved_timezone = self.db.get_setting("iptv_epg_timezone", "local")
        timezone_index = self.iptv_timezone_combo.findData(saved_timezone)
        self.iptv_timezone_combo.setCurrentIndex(timezone_index if timezone_index >= 0 else 0)
        self.iptv_timezone_combo.currentIndexChanged.connect(
            lambda _index: (self.db.set_setting("iptv_epg_timezone", str(self.iptv_timezone_combo.currentData() or "local")), self._refresh_iptv_epg_display())
        )
        settings_layout.addWidget(self.iptv_timezone_combo)
        settings_layout.addWidget(QLabel("Автообновление плейлистов"))
        self.iptv_playlist_refresh_combo = QComboBox()
        self.iptv_playlist_refresh_combo.addItem("Вручную", 0)
        self.iptv_playlist_refresh_combo.addItem("Каждый час", 60)
        self.iptv_playlist_refresh_combo.addItem("Каждые 6 часов", 360)
        self.iptv_playlist_refresh_combo.addItem("Раз в сутки", 1440)
        saved_playlist_interval = int(self.db.get_setting("iptv_playlist_refresh_minutes", "0") or 0)
        playlist_index = self.iptv_playlist_refresh_combo.findData(saved_playlist_interval)
        self.iptv_playlist_refresh_combo.setCurrentIndex(playlist_index if playlist_index >= 0 else 0)
        self.iptv_playlist_refresh_combo.currentIndexChanged.connect(self._on_iptv_playlist_interval_changed)
        settings_layout.addWidget(self.iptv_playlist_refresh_combo)
        settings_note = QLabel(
            "Настройки IPTV хранятся отдельно от общих настроек приложения. "
            "Субтитры и аудиодорожки меняют треки того же LibVLC-плеера; отдельный видео-движок не создаётся."
        )
        settings_note.setWordWrap(True)
        settings_layout.addWidget(settings_note)
        self.iptv_tabs.addTab(settings_page, "Настройки IPTV")


        self.iptv_tabs.currentChanged.connect(
            lambda _index: (
                self._refresh_iptv_sources(),
                self._refresh_iptv_lists(),
                self._on_iptv_selection_changed(),
            )
        )
        layout.addWidget(self.iptv_tabs, 2)

        self.iptv_programme_lbl = QLabel("EPG: программа передач не загружена")
        self.iptv_programme_lbl.setObjectName("IPTVCurrentProgramme")
        self.iptv_programme_lbl.setWordWrap(True)
        self.iptv_programme_lbl.setStyleSheet(
            "color:#F2F6FA; font-size:14px; font-weight:700; padding:4px 8px;"
        )
        layout.addWidget(self.iptv_programme_lbl)
        self.iptv_next_programme_lbl = QLabel("Далее: —")
        self.iptv_next_programme_lbl.setObjectName("IPTVNextProgramme")
        self.iptv_next_programme_lbl.setWordWrap(True)
        self.iptv_next_programme_lbl.setStyleSheet(
            "color:#CAD4DE; font-size:12px; padding:2px 8px;"
        )
        layout.addWidget(self.iptv_next_programme_lbl)
        self.iptv_programme_description_lbl = QLabel("Описание: не предоставлено источником.")
        self.iptv_programme_description_lbl.setObjectName("IPTVProgrammeDescription")
        self.iptv_programme_description_lbl.setWordWrap(True)
        self.iptv_programme_description_lbl.setStyleSheet(
            "color:#AEBBC6; font-size:11px; padding:2px 8px;"
        )
        layout.addWidget(self.iptv_programme_description_lbl)
        self.iptv_programme_progress = QProgressBar()
        self.iptv_programme_progress.setRange(0, 100)
        self.iptv_programme_progress.setValue(0)
        self.iptv_programme_progress.setTextVisible(False)
        self.iptv_programme_progress.setMaximumHeight(8)
        layout.addWidget(self.iptv_programme_progress)
        self.iptv_epg_timer = QTimer(self)
        self.iptv_epg_timer.setInterval(60000)
        self.iptv_epg_timer.timeout.connect(self._refresh_iptv_epg_display)
        self.iptv_epg_timer.start()
        self.iptv_epg_refresh_timer = QTimer(self)
        self.iptv_epg_refresh_timer.timeout.connect(self._refresh_iptv_epg_from_saved_url)
        self._on_iptv_epg_interval_changed(self.iptv_epg_refresh_combo.currentIndex())
        self.iptv_playlist_refresh_timer = QTimer(self)
        self.iptv_playlist_refresh_timer.timeout.connect(self._refresh_iptv_sources_auto)
        self._on_iptv_playlist_interval_changed(self.iptv_playlist_refresh_combo.currentIndex())
        actions = QHBoxLayout()
        self.iptv_previous_button = QPushButton("◀ Предыдущий")
        self.iptv_previous_button.clicked.connect(lambda: self._step_iptv_channel(-1))
        self.iptv_play_button = QPushButton("▶ Смотреть канал")
        self.iptv_play_button.clicked.connect(self.play_selected_iptv_channel)
        self.iptv_pause_button = QPushButton("Пауза / Продолжить")
        self.iptv_pause_button.clicked.connect(self.engine.toggle_play_pause)
        self.iptv_stop_button = QPushButton("Стоп")
        self.iptv_stop_button.clicked.connect(self.engine.stop)
        self.iptv_next_button = QPushButton("Следующий ▶")
        self.iptv_next_button.clicked.connect(lambda: self._step_iptv_channel(1))
        self.iptv_favorite_button = QPushButton("☆ В избранное")
        self.iptv_favorite_button.clicked.connect(self.toggle_iptv_favorite)
        actions.addWidget(self.iptv_previous_button)
        actions.addWidget(self.iptv_play_button)
        actions.addWidget(self.iptv_pause_button)
        actions.addWidget(self.iptv_stop_button)
        actions.addWidget(self.iptv_next_button)
        actions.addWidget(self.iptv_favorite_button)
        actions.addStretch()
        layout.addLayout(actions)
        self.iptv_status_lbl = QLabel("Добавьте M3U/M3U8. Наличие канала в каталоге не гарантирует воспроизведение.")
        self.iptv_status_lbl.setWordWrap(True)
        self.iptv_status_lbl.setStyleSheet("color:#D8E0E8; font-size:12px; padding:4px 6px;")
        layout.addWidget(self.iptv_status_lbl)
        self._apply_iptv_accessibility_styles()
        self._refresh_iptv_lists()
        self._refresh_iptv_sources()
        return page



    def _apply_iptv_accessibility_styles(self):
        """High-contrast, scalable IPTV list/navigation styles in Premium Silver."""
        list_names = (
            "iptv_channel_list", "iptv_all_channels_list",
            "iptv_search_results_list", "iptv_categories_list",
            "iptv_favorites_list", "iptv_history_list",
            "iptv_epg_list", "iptv_countries_list",
            "iptv_sources_list", "iptv_source_channels_list",
            "iptv_availability_list",
        )
        list_style = (
            "QListWidget {"
            " background:rgba(15,22,32,220); color:#E9F0F6;"
            " border:1px solid rgba(180,198,215,.28); border-radius:8px;"
            " font-size:12px; selection-background-color:rgba(91,145,190,.48);"
            " selection-color:#FFFFFF; }"
            "QListWidget::item { padding:7px 10px; min-height:28px;"
            " border-bottom:1px solid rgba(180,198,215,.10); }"
            "QListWidget::item:selected { background:rgba(88,144,191,.52);"
            " color:#FFFFFF; border-left:3px solid #DCE7F1; }"
        )
        for name in list_names:
            widget = getattr(self, name, None)
            if widget is None:
                continue
            widget.setStyleSheet(list_style)
            widget.setUniformItemSizes(True)
            widget.setTextElideMode(Qt.TextElideMode.ElideRight)

        self.iptv_tabs.setStyleSheet(
            "QTabBar::tab { background:#202A36; color:#C2CDD8;"
            " padding:8px 11px; min-height:30px; border:1px solid #354354; }"
            "QTabBar::tab:selected { background:#3C5369; color:#FFFFFF;"
            " border-bottom:3px solid #E1EAF2; font-weight:700; }"
            "QTabBar::tab:!selected:hover { background:#2B3A4A; color:#F3F6F9; }"
        )
        for button in self._iptv_page.findChildren(QPushButton):
            button.setMinimumHeight(max(34, button.minimumHeight()))
            button.setStyleSheet(
                "QPushButton { color:#F0F4F8; background:#34475A;"
                " border:1px solid #657B91; border-radius:7px;"
                " padding:6px 10px; font-size:12px; font-weight:600; }"
                "QPushButton:hover { background:#46617A; border-color:#D7E2EC; }"
                "QPushButton:pressed { background:#263747; }"
                "QPushButton:disabled { color:#7E8B98; background:#252F39; border-color:#394754; }"
            )
        for widget in (
            self.iptv_playlist_url, self.iptv_epg_url,
            self.iptv_search_input, self.iptv_epg_search,
            self.iptv_group_combo, self.iptv_country_combo,
            self.iptv_language_combo,
        ):
            widget.setStyleSheet(
                "QLineEdit, QComboBox { color:#F0F4F8; background:#17222E;"
                " border:1px solid #647B91; border-radius:7px;"
                " padding:7px 9px; font-size:12px; min-height:28px; }"
                "QLineEdit:focus, QComboBox:focus { border:2px solid #C7D6E4; }"
            )

    def _refresh_iptv_epg_display(self):
        channel = self._selected_iptv_channel() or self.iptv_current_channel or {}
        channel_id = match_xmltv_channel_id(channel, self.iptv_epg_channels)
        if not channel_id or not self.iptv_programmes:
            self.iptv_programme_lbl.setText(
                "EPG: для выбранного канала нет однозначного сопоставления или программа не загружена."
            )
            self.iptv_next_programme_lbl.setText("Далее: —")
            if hasattr(self, "iptv_programme_description_lbl"):
                self.iptv_programme_description_lbl.setText(
                    "Описание: программа передач или описание не предоставлены источником."
                )
            self.iptv_programme_progress.setValue(0)
            self._refresh_iptv_epg_list()
            return
        now = datetime.now(timezone.utc)
        current = current_programme(self.iptv_programmes, channel_id, now)
        future = sorted(
            (item for item in self.iptv_programmes
             if item.channel_id == channel_id and item.start > now),
            key=lambda item: item.start,
        )
        mode = str(self.db.get_setting("iptv_epg_timezone", "local"))
        def display_time(value):
            if mode == "utc":
                value = value.astimezone(timezone.utc)
                return value.strftime("%H:%M UTC")
            return value.astimezone().strftime("%H:%M")
        if current:
            start_label = display_time(current.start)
            stop_label = display_time(current.stop) if current.stop else "?"
            self.iptv_programme_lbl.setText(f"Сейчас: {current.title} · {start_label}–{stop_label}")
            if hasattr(self, "iptv_programme_description_lbl"):
                description = str(current.description or "").strip()
                self.iptv_programme_description_lbl.setText(
                    "Описание: " + (description if description else "не предоставлено источником.")
                )
            if current.stop:
                total = max(1.0, (current.stop - current.start).total_seconds())
                elapsed = max(0.0, min(total, (now - current.start).total_seconds()))
                self.iptv_programme_progress.setValue(int(elapsed * 100 / total))
            else:
                self.iptv_programme_progress.setValue(0)
        else:
            self.iptv_programme_lbl.setText("EPG: текущая передача не найдена для текущего времени канала.")
            if hasattr(self, "iptv_programme_description_lbl"):
                self.iptv_programme_description_lbl.setText("Описание: текущая передача отсутствует в XMLTV.")
            self.iptv_programme_progress.setValue(0)
        if future:
            next_item = future[0]
            next_stop = display_time(next_item.stop) if next_item.stop else "?"
            self.iptv_next_programme_lbl.setText(
                f"Далее: {display_time(next_item.start)}–{next_stop} · {next_item.title}"
            )
        else:
            self.iptv_next_programme_lbl.setText("Далее: программа не предоставлена источником.")
        self._refresh_iptv_epg_list()

    def _refresh_iptv_epg_list(self, *_args):
        timer = getattr(self, "iptv_epg_filter_debounce", None)
        if timer is not None:
            timer.start()
            return
        self._refresh_iptv_epg_list_now()

    def _refresh_iptv_epg_list_now(self):
        if not hasattr(self, "iptv_epg_list"):
            return
        self.iptv_epg_list.clear()
        channel = self._selected_iptv_channel() or self.iptv_current_channel or {}
        channel_id = match_xmltv_channel_id(channel, self.iptv_epg_channels)
        query = self.iptv_epg_search.text().strip().casefold()
        mode = str(self.db.get_setting("iptv_epg_timezone", "local"))
        if not channel_id:
            if channel:
                self.iptv_epg_list.addItem("Нет однозначного соответствия XMLTV для выбранного канала.")
            elif not self.iptv_epg_channels:
                self.iptv_epg_list.addItem("Программа передач не загружена. Добавьте URL XMLTV или откройте локальный файл.")
            else:
                self.iptv_epg_list.addItem("Выберите канал, чтобы показать его программу передач.")
            return
        # The XMLTV parser stores programmes sorted by channel/time. Filter only
        # one channel and avoid sorting the provider's full schedule on each key.
        items = [item for item in self.iptv_programmes if item.channel_id == channel_id]
        visible = 0
        self.iptv_epg_list.setUpdatesEnabled(False)
        for programme in items:
            haystack = (programme.title + " " + programme.description + " " + programme.category).casefold()
            if query and query not in haystack:
                continue
            start = programme.start.astimezone(timezone.utc) if mode == "utc" else programme.start.astimezone()
            stop = (
                programme.stop.astimezone(timezone.utc) if mode == "utc"
                else programme.stop.astimezone()
            ) if programme.stop else None
            label = start.strftime("%Y-%m-%d %H:%M")
            if stop is not None:
                label += "–" + stop.strftime("%H:%M")
            label += " · " + programme.title
            if programme.category:
                label += " · " + programme.category
            row = QListWidgetItem(label)
            row.setToolTip(programme.description or "Описание не предоставлено источником.")
            self.iptv_epg_list.addItem(row)
            visible += 1
            if visible >= 500:
                break
        if visible == 0:
            self.iptv_epg_list.addItem("Для выбранного канала в XMLTV нет передач, соответствующих фильтру.")
        elif len(items) > visible:
            self.iptv_epg_list.addItem(
                f"Показано {visible} записей из {len(items)}. Уточните поиск для длинной программы."
            )
        self.iptv_epg_list.setUpdatesEnabled(True)

    def _on_iptv_epg_interval_changed(self, _index):
        minutes = int(self.iptv_epg_refresh_combo.currentData() or 0)
        self.db.set_setting("iptv_epg_refresh_minutes", str(minutes))
        self.iptv_epg_refresh_timer.stop()
        if minutes > 0 and self.db.get_setting("iptv_epg_url", ""):
            self.iptv_epg_refresh_timer.start(minutes * 60 * 1000)

    def _refresh_iptv_epg_from_saved_url(self):
        url = self.db.get_setting("iptv_epg_url", "")
        if url and (self.iptv_import_worker is None or not self.iptv_import_worker.isRunning()):
            self._start_iptv_import("epg", url)


    def _on_iptv_playlist_interval_changed(self, _index):
        minutes = int(self.iptv_playlist_refresh_combo.currentData() or 0)
        self.db.set_setting("iptv_playlist_refresh_minutes", str(minutes))
        self.iptv_playlist_refresh_timer.stop()
        if minutes > 0:
            self.iptv_playlist_refresh_timer.start(minutes * 60 * 1000)

    def _refresh_iptv_sources_auto(self):
        if self.iptv_refresh_queue or (self.iptv_import_worker is not None and self.iptv_import_worker.isRunning()):
            return
        sources = [
            source for source in sorted(self.iptv_library.sources(), key=lambda item: int(item.get("priority", 0)))
            if source.get("enabled", True) and source.get("kind") in ("m3u", "local")
        ]
        self.iptv_refresh_queue = [str(source.get("id")) for source in sources]
        self._load_next_iptv_source()

    def _load_next_iptv_source(self):
        if self.iptv_import_worker is not None and self.iptv_import_worker.isRunning():
            return
        if not self.iptv_refresh_queue:
            return
        source_id = self.iptv_refresh_queue.pop(0)
        source = next((item for item in self.iptv_library.sources() if str(item.get("id")) == source_id), None)
        if not source or not source.get("enabled", True):
            QTimer.singleShot(0, self._load_next_iptv_source)
            return
        kind = "local_playlist" if source.get("kind") == "local" else "playlist"
        self._start_iptv_import(kind, str(source.get("url") or ""), source_id=source_id)

    def _refresh_iptv_sources(self):
        if not hasattr(self, "iptv_sources_list"):
            return
        sources = sorted(
            self.iptv_library.sources(),
            key=lambda item: int(item.get("priority", 0)),
        )
        selected = self.iptv_sources_list.currentItem()
        selected_id = str((selected.data(Qt.UserRole) or {}).get("id") or "") if selected else ""
        channel_counts = {}
        for channel in self.iptv_channels:
            source_id = str(channel.get("source_id") or "")
            if source_id:
                channel_counts[source_id] = channel_counts.get(source_id, 0) + 1

        self.iptv_sources_list.clear()
        if hasattr(self, "iptv_source_channels_list"):
            self.iptv_source_channels_list.clear()
        for source in sources:
            source_id = str(source.get("id") or "")
            state = "включён" if source.get("enabled", True) else "отключён"
            rights = (
                "права подтверждены пользователем"
                if source.get("rights_confirmed_by_user")
                else "права не подтверждены"
            )
            count = channel_counts.get(source_id, 0)
            item = QListWidgetItem(
                f"{source.get('name') or 'Источник'} · {state} · {rights} · каналов: {count}"
            )
            item.setData(Qt.UserRole, source)
            item.setToolTip(str(source.get("url") or ""))
            self.iptv_sources_list.addItem(item)
            if source_id == selected_id:
                self.iptv_sources_list.setCurrentItem(item)

            if hasattr(self, "iptv_source_channels_list"):
                source_item = QListWidgetItem(
                    f"{source.get('name') or 'Источник'} · {source.get('kind') or 'playlist'} · "
                    f"{state} · {rights} · каналов: {count} · приоритет: {source.get('priority', 0)}"
                )
                source_item.setData(Qt.UserRole, source)
                source_item.setToolTip(str(source.get("url") or ""))
                self.iptv_source_channels_list.addItem(source_item)

        if hasattr(self, "iptv_sources_summary_lbl"):
            enabled = sum(1 for source in sources if source.get("enabled", True))
            total_channels = sum(channel_counts.values())
            self.iptv_sources_summary_lbl.setText(
                f"Источников: {len(sources)} · включено: {enabled} · "
                f"каналов по источникам: {total_channels}. "
                "Дважды щёлкните источник, чтобы открыть его управление."
            )

    def _open_iptv_source_in_playlist_manager(self, item):
        source = item.data(Qt.UserRole) if item is not None else None
        source_id = str((source or {}).get("id") or "")
        if not source_id:
            return
        for row in range(self.iptv_sources_list.count()):
            candidate = self.iptv_sources_list.item(row)
            current = candidate.data(Qt.UserRole) or {}
            if str(current.get("id") or "") == source_id:
                self.iptv_sources_list.setCurrentItem(candidate)
                self.iptv_tabs.setCurrentIndex(8)
                return

    def add_iptv_source(self):
        name, ok = QInputDialog.getText(self, "Добавить IPTV-источник", "Название источника:")
        if not ok or not name.strip():
            return
        url, ok = QInputDialog.getText(self, "Добавить IPTV-источник", "HTTP/HTTPS URL M3U/M3U8:")
        if not ok or not url.strip():
            return
        try:
            self.iptv_library.add_source(name.strip(), url.strip())
            self._refresh_iptv_sources()
            self.iptv_playlist_url.setText(url.strip())
            self._start_iptv_import("playlist", url.strip())
        except Exception as exc:
            self.iptv_status_lbl.setText("Источник не добавлен: " + str(exc))


    def confirm_iptv_source_rights(self):
        item = self.iptv_sources_list.currentItem()
        source = item.data(Qt.UserRole) if item is not None else None
        if not source:
            return
        answer = QMessageBox.question(
            self,
            "Подтверждение прав на IPTV",
            "Каталог IPTV-org — общественный список ссылок, а не лицензия на трансляцию. "
            "Подтверждаете, что у вас есть право получать и воспроизводить потоки этого источника, "
            "что он не требует обхода регистрации/подписки/DRM/геоблокировки и что его условия это разрешают?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self.iptv_library.update_source(str(source.get("id")), rights_confirmed_by_user=True)
        for channel in self.iptv_channels:
            if str(channel.get("source_id") or "") == str(source.get("id")):
                channel["rights_confirmed_by_user"] = True
                channel["rights_status"] = "Пользователь подтвердил права"
        self.iptv_library.replace_channels(self.iptv_channels)
        self._refresh_iptv_sources()
        self._refresh_iptv_lists()
        self.iptv_status_lbl.setText("Сохранено пользовательское подтверждение. Это не является юридической проверкой лицензии потока.")

    def rename_iptv_source(self):
        item = self.iptv_sources_list.currentItem()
        source = item.data(Qt.UserRole) if item is not None else None
        if not source:
            return
        name, ok = QInputDialog.getText(
            self, "Переименовать источник", "Новое название:",
            text=str(source.get("name") or "")
        )
        if ok and name.strip():
            self.iptv_library.update_source(str(source.get("id")), name=name.strip())
            self._refresh_iptv_sources()

    def remove_iptv_source(self):
        item = self.iptv_sources_list.currentItem()
        source = item.data(Qt.UserRole) if item is not None else None
        if not source:
            return
        if self.iptv_library.remove_source(str(source.get("id"))):
            self.iptv_channels = self.iptv_library.channels()
            self._refresh_iptv_sources()
            self._refresh_iptv_lists()
            self.iptv_status_lbl.setText("Источник и его каналы удалены; файлы и другие источники не затронуты.")


    def toggle_selected_iptv_source(self):
        item = self.iptv_sources_list.currentItem()
        source = item.data(Qt.UserRole) if item is not None else None
        if not source:
            return
        enabled = not bool(source.get("enabled", True))
        self.iptv_library.update_source(str(source.get("id")), enabled=enabled)
        self._refresh_iptv_sources()
        self._refresh_iptv_lists()

    def move_selected_iptv_source(self, direction):
        item = self.iptv_sources_list.currentItem()
        source = item.data(Qt.UserRole) if item is not None else None
        if not source:
            return
        sources = sorted(self.iptv_library.sources(), key=lambda value: int(value.get("priority", 0)))
        index = next((i for i, value in enumerate(sources) if str(value.get("id")) == str(source.get("id"))), -1)
        target = index + int(direction)
        if index < 0 or target < 0 or target >= len(sources):
            return
        sources[index], sources[target] = sources[target], sources[index]
        for position, value in enumerate(sources):
            self.iptv_library.update_source(str(value.get("id")), priority=position)
        self._refresh_iptv_sources()
        self.iptv_sources_list.setCurrentRow(target)

    def load_selected_iptv_source(self):
        item = self.iptv_sources_list.currentItem()
        source = item.data(Qt.UserRole) if item is not None else None
        if not source:
            return
        kind = "local_playlist" if source.get("kind") == "local" else "playlist"
        self._start_iptv_import(kind, str(source.get("url") or ""), source_id=str(source.get("id") or ""))


    def export_iptv_playlist(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Экспорт IPTV-плейлиста", "krai_iptv_backup.m3u",
            "M3U (*.m3u);;Все файлы (*.*)"
        )
        if not path:
            return
        try:
            lines = ["#EXTM3U"]
            for channel in self.iptv_channels:
                def safe(value):
                    return str(value or "").replace('"', "").replace("\\r", " ").replace("\\n", " ").strip()
                attrs = []
                for key, value in (
                    ("tvg-id", channel.get("tvg_id")),
                    ("tvg-logo", channel.get("logo")),
                    ("group-title", channel.get("group")),
                    ("tvg-country", channel.get("country")),
                    ("tvg-language", channel.get("language")),
                ):
                    if value:
                        attrs.append(f'{key}="{safe(value)}"')
                lines.append("#EXTINF:-1 " + " ".join(attrs) + "," + safe(channel.get("name")))
                lines.append(safe(channel.get("url")))
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write("\n".join(lines) + "\n")
            self.iptv_status_lbl.setText(f"Резервная копия плейлиста сохранена: {path}")
        except OSError as exc:
            self.iptv_status_lbl.setText("Ошибка экспорта: " + str(exc))


    def _on_iptv_buffer_changed(self, value):
        value = max(500, min(5000, int(value)))
        self.db.set_setting("iptv_network_caching_ms", str(value))
        self.iptv_buffer_value_lbl.setText(f"{value} мс")

    def _schedule_iptv_reconnect(self):
        checkbox = getattr(self, "iptv_auto_reconnect_checkbox", None)
        if checkbox is not None and not checkbox.isChecked():
            return
        channel = self.iptv_current_channel
        if not channel or not channel.get("rights_confirmed_by_user", False):
            return
        status = str(channel.get("availability_status") or "")
        if status in ("Требует авторизации", "Доступ запрещён · проверьте права/регион", "Ошибка формата"):
            return
        delays = (2, 5, 10)
        if self.iptv_reconnect_attempt >= len(delays):
            self.iptv_status_lbl.setText("IPTV: автоматические попытки исчерпаны. Проверьте источник вручную.")
            return
        delay = delays[self.iptv_reconnect_attempt]
        self.iptv_reconnect_attempt += 1
        self.iptv_reconnect_generation += 1
        generation = self.iptv_reconnect_generation
        self.iptv_status_lbl.setText(f"Временная ошибка. Повторное подключение через {delay} сек. (попытка {self.iptv_reconnect_attempt}/3).")
        QTimer.singleShot(delay * 1000, lambda token=generation: self._retry_iptv_channel(token))

    def _retry_iptv_channel(self, generation):
        if generation != self.iptv_reconnect_generation:
            return
        channel = self.iptv_current_channel
        if not channel or not channel.get("rights_confirmed_by_user", False):
            return
        self._play_iptv_channel(channel, _retry=True)

    def _on_iptv_auto_start_changed(self, enabled):
        self.db.set_setting("iptv_auto_start_last", "1" if enabled else "0")
        if enabled and not self.iptv_remember_last_checkbox.isChecked():
            self.iptv_remember_last_checkbox.setChecked(True)

    def _restore_last_iptv_channel(self):
        if self._shutdown_requested or self.db.get_setting("iptv_auto_start_last", "0") != "1":
            return
        try:
            saved = json.loads(self.db.get_setting("iptv_last_channel", "{}"))
        except (TypeError, ValueError):
            saved = {}
        url = str(saved.get("url") or "")
        channel = next((item for item in self.iptv_channels if str(item.get("url") or "") == url), None)
        if channel:
            self.switch_page("iptv")
            self._play_iptv_channel(channel)
        else:
            self.iptv_status_lbl.setText("Последний канал не найден в сохранённых плейлистах.")

    def load_iptv_russian_catalog(self):
        from ..core.iptv import RUSSIAN_CATALOG_URL
        self.iptv_playlist_url.setText(RUSSIAN_CATALOG_URL)
        self._start_iptv_import("russian_catalog", RUSSIAN_CATALOG_URL)

    def load_iptv_russian_language_catalog(self):
        from ..core.iptv import RUSSIAN_LANGUAGE_CATALOG_URL
        self.iptv_playlist_url.setText(RUSSIAN_LANGUAGE_CATALOG_URL)
        self._start_iptv_import("playlist", RUSSIAN_LANGUAGE_CATALOG_URL)

    def _iptv_current_list(self):
        index = self.iptv_tabs.currentIndex()
        if index == 1:
            return self.iptv_all_channels_list
        if index == 2:
            return self.iptv_search_results_list
        if index == 4:
            return self.iptv_favorites_list
        if index == 5:
            return self.iptv_history_list
        if index == 10:
            return self.iptv_availability_list
        return self.iptv_channel_list

    def _populate_iptv_channel_view(self, target, channels, selected_url=""):
        target.setUpdatesEnabled(False)
        target.blockSignals(True)
        target.clear()
        for channel in channels:
            status = str(channel.get("availability_status") or "Не проверен")
            rights = str(channel.get("rights_status") or "Права не подтверждены")
            item = QListWidgetItem(
                f"{channel.get('name') or 'Без названия'} · "
                f"{channel.get('country') or '—'} · "
                f"{channel.get('group') or 'Без категории'} · {status} · {rights}"
            )
            item.setToolTip(
                f"{channel.get('name') or 'Без названия'}\n"
                f"Категория: {channel.get('group') or 'Без категории'}\n"
                f"Источник: {channel.get('source') or '—'}\n"
                f"Состояние: {status}\n{rights}"
            )
            item.setData(Qt.UserRole, channel)
            target.addItem(item)
            logo_url = str(channel.get("logo") or "")
            if logo_url.startswith("https://"):
                self._load_iptv_logo(item, logo_url)
            if str(channel.get("url") or "") == selected_url:
                target.setCurrentItem(item)
        target.blockSignals(False)
        target.setUpdatesEnabled(True)

    def _select_iptv_category_item(self, item):
        category = str(item.data(Qt.UserRole) or "") if item is not None else ""
        index = self.iptv_group_combo.findData(category)
        if index >= 0:
            self.iptv_group_combo.setCurrentIndex(index)
            self.iptv_tabs.setCurrentIndex(2)

    def _select_iptv_country_item(self, item):
        country = str(item.data(Qt.UserRole) or "") if item is not None else ""
        index = self.iptv_country_combo.findData(country)
        if index >= 0:
            self.iptv_country_combo.setCurrentIndex(index)
            self.iptv_tabs.setCurrentIndex(2)

    def _refresh_iptv_lists(self, *_args):
        """Debounce expensive list rebuilds while a user types or changes filters."""
        timer = getattr(self, "iptv_filter_debounce", None)
        if timer is not None:
            timer.start()
            return
        self._refresh_iptv_lists_now()

    def _refresh_iptv_lists_now(self):
        if not hasattr(self, "iptv_channel_list"):
            return
        selected = self._selected_iptv_channel()
        selected_url = (
            str(selected.get("url") or "") if selected
            else str(getattr(self, "iptv_selected_channel_url", "") or
                     (self.iptv_current_channel or {}).get("url") or "")
        )
        query = self.iptv_search_input.text().strip().casefold()
        old_group = self.iptv_group_combo.currentData()
        old_country = self.iptv_country_combo.currentData()
        old_language = self.iptv_language_combo.currentData()
        enabled_source_ids = {
            str(source.get("id")) for source in self.iptv_library.sources()
            if source.get("enabled", True)
        }
        channels = [
            item for item in self.iptv_channels
            if not item.get("source_id") or str(item.get("source_id")) in enabled_source_ids
        ]
        source_priority = {
            str(source.get("id")): int(source.get("priority", 0))
            for source in self.iptv_library.sources()
        }
        channels.sort(key=lambda c: (
            0 if str(c.get("country", "")).casefold() in ("ru", "russia", "россия")
                 or str(c.get("language", "")).casefold() in ("ru", "rus", "russian", "русский") else 1,
            source_priority.get(str(c.get("source_id") or ""), 9999),
            str(c.get("name", "")).casefold(),
        ))
        unique_channels = []
        seen_urls = set()
        for channel in channels:
            # URL paths and query parameters can be case-sensitive.
            url_key = stream_url_identity(str(channel.get("url") or ""))
            if not url_key or url_key in seen_urls:
                continue
            seen_urls.add(url_key)
            unique_channels.append(channel)
        channels = unique_channels
        groups = sorted(
            {str(c.get("group") or "Без категории") for c in channels}
            | {str(category) for c in channels for category in (c.get("categories") or []) if category},
            key=str.casefold,
        )
        self.iptv_group_combo.blockSignals(True)
        self.iptv_group_combo.clear()
        self.iptv_group_combo.addItem("Все категории", "")
        for group_name in groups:
            self.iptv_group_combo.addItem(group_name, group_name)
        group_index = self.iptv_group_combo.findData(old_group)
        self.iptv_group_combo.setCurrentIndex(group_index if group_index >= 0 else 0)
        self.iptv_group_combo.blockSignals(False)
        countries = sorted({str(c.get("country") or "").upper() for c in channels if c.get("country")}, key=str.casefold)
        self.iptv_country_combo.blockSignals(True)
        self.iptv_country_combo.clear()
        self.iptv_country_combo.addItem("Все страны", "")
        for country in countries:
            self.iptv_country_combo.addItem(country, country)
        country_index = self.iptv_country_combo.findData(old_country)
        self.iptv_country_combo.setCurrentIndex(country_index if country_index >= 0 else 0)
        self.iptv_country_combo.blockSignals(False)
        languages = sorted({str(c.get("language") or "").casefold() for c in channels if c.get("language")}, key=str.casefold)
        self.iptv_language_combo.blockSignals(True)
        self.iptv_language_combo.clear()
        self.iptv_language_combo.addItem("Все языки", "")
        for language in languages:
            self.iptv_language_combo.addItem(language, language)
        language_index = self.iptv_language_combo.findData(old_language)
        self.iptv_language_combo.setCurrentIndex(language_index if language_index >= 0 else 0)
        self.iptv_language_combo.blockSignals(False)
        group = str(self.iptv_group_combo.currentData() or "")
        country = str(self.iptv_country_combo.currentData() or "")
        language = str(self.iptv_language_combo.currentData() or "")
        filtered = []
        for channel in channels:
            haystack = " ".join(
                [str(channel.get(k) or "") for k in ("name", "country", "language", "group", "tvg_id")]
                + [str(value) for value in (channel.get("categories") or [])]
            ).casefold()
            if query and query not in haystack:
                continue
            channel_categories = set(channel.get("categories") or [])
            if group and group != str(channel.get("group") or "Без категории") and group not in channel_categories:
                continue
            if country and str(channel.get("country") or "").upper() != country:
                continue
            if language and str(channel.get("language") or "").casefold() != language:
                continue
            filtered.append(channel)
        active_tab = self.iptv_tabs.currentIndex()
        if active_tab == 0:
            self.iptv_channel_list.setUpdatesEnabled(False)
            self.iptv_channel_list.blockSignals(True)
            self.iptv_channel_list.clear()
            for channel in filtered:
                status = str(channel.get("availability_status") or "Не проверен")
                rights = str(channel.get("rights_status") or "Права не подтверждены")
                item = QListWidgetItem(
                    f"{channel.get('name') or 'Без названия'} · "
                    f"{channel.get('country') or '—'} · "
                    f"{channel.get('group') or 'Без категории'} · {status} · {rights}"
                )
                item.setToolTip(
                    f"{channel.get('name') or 'Без названия'}\n"
                    f"Категория: {channel.get('group') or 'Без категории'}\n"
                    f"Источник: {channel.get('source') or '—'}\n"
                    f"Состояние: {status}\n{rights}"
                )
                item.setData(Qt.UserRole, channel)
                if os.path.exists(self.logo_path):
                    item.setIcon(QIcon(self.logo_path))
                self.iptv_channel_list.addItem(item)
                logo_url = str(channel.get("logo") or "")
                if logo_url.startswith("https://"):
                    self._load_iptv_logo(item, logo_url)
                if channel.get("url") == selected_url:
                    self.iptv_channel_list.setCurrentItem(item)
            self.iptv_channel_list.blockSignals(False)
            self.iptv_channel_list.setUpdatesEnabled(True)
        elif active_tab == 1:
            self._populate_iptv_channel_view(self.iptv_all_channels_list, channels, selected_url)
        elif active_tab == 2:
            self._populate_iptv_channel_view(self.iptv_search_results_list, filtered, selected_url)
        elif active_tab == 3:
            category_counts = {}
            for channel in channels:
                for category in set(channel.get("categories") or []) | {str(channel.get("group") or "Без категории")}:
                    category = str(category or "").strip()
                    if category:
                        category_counts[category] = category_counts.get(category, 0) + 1
                if str(channel.get("country") or "").upper() not in ("", "RU", "RUS", "RUSSIA", "РОССИЯ"):
                    category_counts["Другие страны"] = category_counts.get("Другие страны", 0) + 1
            self.iptv_categories_list.clear()
            self.iptv_categories_list.setUpdatesEnabled(False)
            for category, count in sorted(category_counts.items(), key=lambda pair: pair[0].casefold()):
                item = QListWidgetItem(f"{category} · {count}")
                item.setData(Qt.UserRole, category)
                self.iptv_categories_list.addItem(item)
            self.iptv_categories_list.setUpdatesEnabled(True)
        elif active_tab == 4:
            favorite_urls = set(self.iptv_library.favorites())
            self.iptv_favorites_list.clear()
            self.iptv_favorites_list.setUpdatesEnabled(False)
            for channel in channels:
                if channel.get("url") in favorite_urls:
                    item = QListWidgetItem(str(channel.get("name") or channel.get("url")))
                    item.setData(Qt.UserRole, channel)
                    self.iptv_favorites_list.addItem(item)
            self.iptv_favorites_list.setUpdatesEnabled(True)
        elif active_tab == 5:
            self.iptv_history_list.clear()
            self.iptv_history_list.setUpdatesEnabled(False)
            known = {str(c.get("url")): c for c in channels}
            for entry in self.iptv_library.history():
                channel = dict(known.get(str(entry.get("url")), entry))
                item = QListWidgetItem(str(channel.get("name") or channel.get("url")))
                item.setData(Qt.UserRole, channel)
                self.iptv_history_list.addItem(item)
            self.iptv_history_list.setUpdatesEnabled(True)
        elif active_tab == 7:
            country_counts = {}
            for channel in channels:
                country_value = str(channel.get("country") or "").upper()
                if country_value:
                    country_counts[country_value] = country_counts.get(country_value, 0) + 1
            self.iptv_countries_list.clear()
            self.iptv_countries_list.setUpdatesEnabled(False)
            for country_value, count in sorted(country_counts.items(), key=lambda pair: pair[0].casefold()):
                item = QListWidgetItem(f"{country_value} · {count}")
                item.setData(Qt.UserRole, country_value)
                self.iptv_countries_list.addItem(item)
            self.iptv_countries_list.setUpdatesEnabled(True)
        elif active_tab == 10:
            self._populate_iptv_channel_view(self.iptv_availability_list, channels, selected_url)

        self.iptv_status_lbl.setText(f"Каналов: {len(channels)} · по фильтру: {len(filtered)}. Поток ещё не проверен.")
        self._on_iptv_selection_changed()


    def _load_iptv_logo(self, item, url):
        """Load each HTTPS channel logo once; list rebuilds reuse the cache."""
        if not url.startswith("https://"):
            return
        cached = self.iptv_logo_cache.get(url)
        if cached is not None:
            item.setIcon(cached)
            return
        if url in self.iptv_logo_pending:
            return
        try:
            request = QNetworkRequest(QUrl(url))
            request.setTransferTimeout(5000)
            reply = self._online_artwork_manager.get(request)
            self.iptv_artwork_replies[reply] = url
            self.iptv_logo_pending.add(url)
            reply.finished.connect(lambda current=reply: self._finish_iptv_logo(current))
        except Exception:
            logger.debug("Could not request IPTV channel logo", exc_info=True)

    def _finish_iptv_logo(self, reply):
        url = self.iptv_artwork_replies.pop(reply, "")
        if url:
            self.iptv_logo_pending.discard(url)
        try:
            payload = bytes(reply.readAll())
            pixmap = QPixmap()
            if url and pixmap.loadFromData(payload):
                icon = QIcon(pixmap.scaled(48, 48, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                self.iptv_logo_cache[url] = icon
                for widget_name in (
                    "iptv_channel_list", "iptv_all_channels_list",
                    "iptv_search_results_list", "iptv_favorites_list",
                    "iptv_history_list", "iptv_availability_list",
                ):
                    widget = getattr(self, widget_name, None)
                    if widget is None:
                        continue
                    for row_index in range(widget.count()):
                        item = widget.item(row_index)
                        data = item.data(Qt.UserRole)
                        if isinstance(data, dict) and str(data.get("logo") or "") == url:
                            item.setIcon(icon)
        except (RuntimeError, TypeError, ValueError):
            logger.debug("Could not apply IPTV logo", exc_info=True)
        finally:
            reply.deleteLater()

    def _selected_iptv_channel(self):
        item = self._iptv_current_list().currentItem()
        data = item.data(Qt.UserRole) if item is not None else None
        return data if isinstance(data, dict) else None

    def _on_iptv_selection_changed(self):
        channel = self._selected_iptv_channel()
        if channel and channel.get("url"):
            self.iptv_selected_channel_url = str(channel.get("url"))
        self.iptv_play_button.setEnabled(bool(channel and channel.get("url")))
        self.iptv_favorite_button.setEnabled(bool(channel))
        if not channel:
            self.iptv_programme_lbl.setText("EPG: выберите канал")
            self.iptv_next_programme_lbl.setText("Далее: —")
            if hasattr(self, "iptv_programme_description_lbl"):
                self.iptv_programme_description_lbl.setText(
                    "Описание: выберите канал, чтобы показать описание передачи."
                )
            self.iptv_programme_progress.setValue(0)
            self._refresh_iptv_epg_list()
            return
        favorite = channel.get("url") in self.iptv_library.favorites()
        self.iptv_favorite_button.setText("★ В избранном" if favorite else "☆ В избранное")
        self._refresh_iptv_epg_display()

    def _play_iptv_library_item(self, item):
        data = item.data(Qt.UserRole) if item is not None else None
        if isinstance(data, dict):
            self._play_iptv_channel(data)

    def play_selected_iptv_channel(self):
        self._play_iptv_channel(self._selected_iptv_channel())

    def _play_iptv_channel(self, channel, _retry=False):
        if not _retry:
            self.iptv_reconnect_generation += 1
            self.iptv_reconnect_attempt = 0
        if not channel or not channel.get("url"):
            self.iptv_status_lbl.setText("Выберите IPTV-канал.")
            return
        stream_scheme = str(channel.get("url") or "").partition(":")[0].casefold()
        if stream_scheme not in ALLOWED_STREAM_SCHEMES:
            self.iptv_status_lbl.setText(
                "Неподдерживаемый протокол. Разрешены HTTP(S), RTSP(S), RTMP(S), RTP, UDP, MMS и SRT."
            )
            return
        if not channel.get("rights_confirmed_by_user", False):
            answer = QMessageBox.question(
                self,
                "Источник IPTV не проверен",
                "Для этого источника нет подтверждения прав на трансляцию. IPTV-org не предоставляет "
                "права на каналы. Продолжайте только если вы проверили официальные условия вещателя и "
                "имеете право на воспроизведение. Не используйте потоки, требующие обхода входа, подписки, "
                "DRM или региональных ограничений. Подтвердить права для этого источника?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                self.iptv_status_lbl.setText("Запуск отменён: права на источник не подтверждены.")
                return
            source_id = str(channel.get("source_id") or "")
            if source_id:
                self.iptv_library.update_source(source_id, rights_confirmed_by_user=True)
                for saved in self.iptv_channels:
                    if str(saved.get("source_id") or "") == source_id:
                        saved["rights_confirmed_by_user"] = True
                        saved["rights_status"] = "Пользователь подтвердил права"
                self.iptv_library.replace_channels(self.iptv_channels)
            channel["rights_confirmed_by_user"] = True
            channel["rights_status"] = "Пользователь подтвердил права"
        self.iptv_current_channel = dict(channel)
        self.iptv_current_channel.pop("last_error", None)
        self.iptv_current_channel["availability_status"] = "Проверяется"
        self.iptv_current_channel["video_frame_confirmed"] = False
        self.iptv_current_channel["audio_loopback_status"] = "pending"
        self.iptv_current_channel["playback_duration_confirmed"] = False
        self.iptv_current_channel["playing_duration_seconds"] = 0.0
        self.iptv_playback_generation += 1
        self.iptv_playing_since = 0.0
        self._persist_iptv_channel_status(self.iptv_current_channel)
        if self.pages.currentIndex() == 4:
            try:
                self.iptv_video_surface.setAttribute(Qt.WA_NativeWindow, True)
                self.engine.set_video_output(int(self.iptv_video_surface.winId()), force=True)
            except Exception:
                logger.exception("Could not bind LibVLC to IPTV video surface")
        info = {
            "file_path": str(channel["url"]),
            "title": str(channel.get("name") or "IPTV"),
            "artist": str(channel.get("group") or "Телевидение"),
            "media_type": "video",
            "provider": "IPTV",
            "is_online": True,
            "tvg_id": str(channel.get("tvg_id") or ""),
            "source_url": str(channel.get("source") or ""),
            "network_cache_ms": int(self.db.get_setting("iptv_network_caching_ms", "1500") or 1500),
        }
        self.engine.load_and_play(str(channel["url"]), media_info=info)
        self.iptv_status_lbl.setText("LibVLC открывает канал. Ожидается подтверждение Playing.")

    def toggle_iptv_favorite(self):
        channel = self._selected_iptv_channel()
        if not channel:
            return
        self.iptv_library.toggle_favorite(str(channel.get("url") or ""))
        self._refresh_iptv_lists()

    def load_iptv_playlist_url(self):
        url = self.iptv_playlist_url.text().strip()
        if url:
            kind = (
                "russian_catalog"
                if stream_url_identity(url) == stream_url_identity(RUSSIAN_CATALOG_URL)
                else "playlist"
            )
            self._start_iptv_import(kind, url)
        else:
            self.iptv_status_lbl.setText("Укажите URL M3U/M3U8.")

    def load_iptv_epg_url(self):
        url = self.iptv_epg_url.text().strip()
        if url:
            self.db.set_setting("iptv_epg_url", url)
            self.db.set_setting("iptv_epg_local_path", "")
            self._on_iptv_epg_interval_changed(self.iptv_epg_refresh_combo.currentIndex())
            self._start_iptv_import("epg", url)
        else:
            self.iptv_status_lbl.setText("Укажите URL XMLTV.")

    def _start_iptv_import(self, kind, url, source_id=""):
        if getattr(self, "_shutdown_requested", False):
            return
        request = (str(kind), str(url or ""), str(source_id or ""))
        current = getattr(self, "iptv_import_worker", None)
        if current is not None and current.isRunning():
            # Latest user request wins. Cancel the previous HTTP read before
            # starting a replacement; never leave an invisible request queue.
            self.iptv_import_generation += 1
            self.iptv_queued_import = request
            current.cancel()
            self.iptv_status_lbl.setText(
                "Отменяем предыдущую загрузку и запускаем последний запрос…"
            )
            return
        self._launch_iptv_import(*request)

    def _launch_iptv_import(self, kind, url, source_id=""):
        if getattr(self, "_shutdown_requested", False):
            return
        self.iptv_import_generation += 1
        generation = self.iptv_import_generation
        self.iptv_pending_source_id = str(source_id or "")
        self.iptv_pending_source_url = str(url or "")
        self.iptv_status_lbl.setText("Загружаем источник в фоне…")
        worker = IPTVImportWorker(kind, url, self)
        worker._iptv_import_generation = generation
        # Connect to QObject-bound receivers. Qt then applies AutoConnection's
        # queued delivery into the GUI thread instead of running a contextless
        # lambda from the worker thread.
        worker.completed.connect(self._on_iptv_import_worker_completed)
        worker.finished.connect(self._on_iptv_import_worker_finished)
        self.iptv_import_worker = worker
        worker.start()

    def _on_iptv_import_worker_completed(self, kind, result, error):
        worker = self.sender()
        generation = getattr(worker, "_iptv_import_generation", self.iptv_import_generation)
        if self._shutdown_requested or generation != self.iptv_import_generation:
            return
        self._on_iptv_import_completed(kind, result, error)

    def _on_iptv_import_worker_finished(self):
        worker = self.sender()
        if worker is None:
            return
        generation = getattr(worker, "_iptv_import_generation", self.iptv_import_generation)
        if self.iptv_import_worker is worker:
            self.iptv_import_worker = None
        worker.deleteLater()
        if self._shutdown_requested:
            return
        queued = self.iptv_queued_import
        if queued is not None:
            self.iptv_queued_import = None
            QTimer.singleShot(0, lambda request=queued: self._launch_iptv_import(*request))
            return
        if generation == self.iptv_import_generation:
            QTimer.singleShot(0, self._load_next_iptv_source)

    def _on_iptv_import_completed(self, kind, result, error):
        if error:
            self.iptv_status_lbl.setText("Ошибка источника: " + error)
            return
        if kind in ("playlist", "local_playlist", "russian_catalog"):
            channels = [item.as_dict() if hasattr(item, "as_dict") else dict(item) for item in result]
            source_id = str(getattr(self, "iptv_pending_source_id", "") or "")
            source_url = str(getattr(self, "iptv_pending_source_url", "") or "")
            source = next((item for item in self.iptv_library.sources()
                           if (source_id and str(item.get("id")) == source_id)
                           or (source_url and stream_url_identity(str(item.get("url") or "")) == stream_url_identity(source_url))), None)
            if source is None and source_url:
                source_name = "Российский каталог IPTV-org" if kind == "russian_catalog" else source_url
                try:
                    source = self.iptv_library.add_source(source_name, source_url)
                except Exception:
                    source = None
            if source is not None:
                self.iptv_library.replace_source_channels(source, channels)
                self._refresh_iptv_sources()
            else:
                self.iptv_library.replace_channels(channels)
            self.iptv_channels = self.iptv_library.channels()
            self._refresh_iptv_lists()
            self.iptv_status_lbl.setText(
                f"Загружено записей: {len(channels)}. Все потоки имеют статус «Не проверен» до реального запуска."
            )
        elif kind in ("epg", "epg_file"):
            self.iptv_epg_channels, self.iptv_programmes = result
            self.iptv_status_lbl.setText(f"EPG: {len(self.iptv_epg_channels)} каналов, {len(self.iptv_programmes)} передач.")
            self._on_iptv_selection_changed()
            self._refresh_iptv_epg_display()

    def load_iptv_playlist_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Открыть IPTV-плейлист", "", "M3U (*.m3u *.m3u8);;Все файлы (*.*)")
        if not path:
            return
        try:
            source = next((item for item in self.iptv_library.sources()
                           if item.get("kind") == "local" and str(item.get("url")) == os.path.abspath(path)), None)
            if source is None:
                source = self.iptv_library.add_source(os.path.basename(path), os.path.abspath(path), kind="local")
            self._refresh_iptv_sources()
            self._start_iptv_import("local_playlist", os.path.abspath(path), source_id=str(source.get("id") or ""))
        except Exception as exc:
            self.iptv_status_lbl.setText("Ошибка плейлиста: " + str(exc))

    def load_iptv_epg_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Открыть XMLTV EPG", "", "XMLTV (*.xml *.xmltv *.gz);;Все файлы (*.*)")
        if not path:
            return
        self.db.set_setting("iptv_epg_local_path", os.path.abspath(path))
        self.db.set_setting("iptv_epg_url", "")
        self.iptv_epg_refresh_timer.stop()
        self._start_iptv_import("epg_file", os.path.abspath(path))

    def _restore_saved_iptv_epg(self):
        local_path = self.db.get_setting("iptv_epg_local_path", "")
        remote_url = self.db.get_setting("iptv_epg_url", "")
        if local_path:
            if os.path.isfile(local_path):
                self._start_iptv_import("epg_file", local_path)
            else:
                self.iptv_status_lbl.setText("Сохранённый локальный XMLTV-файл не найден.")
        elif remote_url:
            self.iptv_epg_url.setText(remote_url)
            self._start_iptv_import("epg", remote_url)


    def _persist_iptv_channel_status(self, channel):
        url = str(channel.get("url") or "")
        if not url:
            return
        source_id = str(channel.get("source_id") or "")
        updated = []
        for item in self.iptv_channels:
            current = dict(item)
            same_url = str(current.get("url") or "") == url
            same_source = not source_id or str(current.get("source_id") or "") == source_id
            if same_url and same_source:
                current.update(channel)
            updated.append(current)
        self.iptv_channels = updated
        self.iptv_library.replace_channels(updated)

    def _start_iptv_audio_probe(self):
        """Start/reuse WASAPI loopback capture without blocking the GUI thread."""
        if getattr(self, "_shutdown_requested", False):
            return
        self.iptv_audio_probe_generation += 1
        generation = self.iptv_audio_probe_generation
        self.iptv_audio_probe_error = False
        self.iptv_audio_probe_samples = 0
        self.iptv_audio_probe_peak = 0.0
        self._iptv_audio_probe_wanted = True
        if self.iptv_current_channel:
            self.iptv_current_channel["audio_loopback_status"] = "pending"

        worker = self.iptv_audio_monitor
        if worker is not None:
            try:
                running = worker.isRunning()
                stopping = worker.isInterruptionRequested() if running else True
            except RuntimeError:
                running = False
                stopping = True
                self.iptv_audio_monitor = None

            if worker is not None and running and not stopping:
                # The WASAPI source is system-wide. A healthy existing capture
                # can serve the newly selected IPTV channel; do not create a
                # second recorder or interrupt this one.
                QTimer.singleShot(
                    6000,
                    lambda token=generation: self._finish_iptv_audio_probe(token),
                )
                return

            if worker is not None:
                # The previous capture is stopping, or its finished signal is
                # queued. Retain its QThread and start exactly one replacement
                # from the finished callback.
                self._iptv_audio_probe_restart = True
                if running:
                    worker.stop_capture()
                return

        self._launch_iptv_audio_probe_worker(generation)

    def _launch_iptv_audio_probe_worker(self, generation):
        if (
            generation != self.iptv_audio_probe_generation
            or not self._iptv_audio_probe_wanted
            or getattr(self, "_shutdown_requested", False)
        ):
            return
        worker = AudioSpectrumWorker(self)
        worker.spectrum_ready.connect(
            lambda values, current=worker:
                self._on_iptv_audio_spectrum_from_worker(current, values)
        )
        worker.capture_error.connect(
            lambda message, current=worker:
                self._on_iptv_audio_probe_error_from_worker(current, message)
        )
        worker.finished.connect(self._on_iptv_audio_probe_worker_finished)
        self.iptv_audio_monitor = worker
        self._iptv_audio_probe_restart = False
        worker.start()
        QTimer.singleShot(
            6000,
            lambda token=generation: self._finish_iptv_audio_probe(token),
        )

    def _on_iptv_audio_probe_worker_finished(self):
        worker = self.sender()
        if worker is None:
            return
        if self.iptv_audio_monitor is worker:
            self.iptv_audio_monitor = None
        try:
            worker.deleteLater()
        except RuntimeError:
            pass

        restart_requested = self._iptv_audio_probe_restart
        self._iptv_audio_probe_restart = False
        if (
            restart_requested
            and self._iptv_audio_probe_wanted
            and not getattr(self, "_shutdown_requested", False)
        ):
            self._launch_iptv_audio_probe_worker(self.iptv_audio_probe_generation)

    def _on_iptv_audio_spectrum_from_worker(self, worker, values):
        if worker is not self.iptv_audio_monitor:
            return
        try:
            if worker.isInterruptionRequested():
                return
        except RuntimeError:
            return
        self._on_iptv_audio_spectrum(values)

    def _on_iptv_audio_probe_error_from_worker(self, worker, message):
        if worker is not self.iptv_audio_monitor:
            return
        try:
            if worker.isInterruptionRequested():
                return
        except RuntimeError:
            return
        self._on_iptv_audio_probe_error(message)

    def _on_iptv_audio_spectrum(self, values):
        try:
            peak = max(float(value) for value in values) if values else 0.0
        except (TypeError, ValueError):
            return
        self.iptv_audio_probe_peak = max(self.iptv_audio_probe_peak, peak)
        if peak > 0.025:
            self.iptv_audio_probe_samples += 1

    def _on_iptv_audio_probe_error(self, message):
        logger.info("IPTV WASAPI loopback probe unavailable: %s", message)
        self.iptv_audio_probe_error = True
        if self.iptv_current_channel:
            self.iptv_current_channel["audio_loopback_status"] = "unavailable"
            self._update_iptv_acceptance_status(self.iptv_current_channel)

    def _finish_iptv_audio_probe(self, generation=None):
        if generation is not None and generation != self.iptv_audio_probe_generation:
            return
        self._iptv_audio_probe_wanted = False
        self._iptv_audio_probe_restart = False
        worker = self.iptv_audio_monitor
        if worker is not None:
            try:
                if worker.isRunning():
                    # Stop asynchronously. The QThread remains referenced and
                    # is tracked by the application close barrier until finished.
                    worker.stop_capture()
            except RuntimeError:
                self.iptv_audio_monitor = None
        channel = self.iptv_current_channel
        if not channel:
            return
        channel["audio_loopback_status"] = (
            "unavailable" if self.iptv_audio_probe_error
            else ("detected" if self.iptv_audio_probe_samples >= 3 else "not_detected")
        )
        self._update_iptv_acceptance_status(channel)

    def _stop_iptv_audio_probe(self):
        self.iptv_audio_probe_generation += 1
        self._iptv_audio_probe_wanted = False
        self._iptv_audio_probe_restart = False
        worker = self.iptv_audio_monitor
        if worker is not None:
            try:
                if worker.isRunning():
                    worker.stop_capture()
                    # Do not call wait() here: this method is reached from GUI
                    # channel/state handlers. The finished callback owns cleanup.
            except RuntimeError:
                self.iptv_audio_monitor = None

    def _update_iptv_acceptance_status(self, channel):
        frame = bool(channel.get("video_frame_confirmed"))
        audio = channel.get("audio_loopback_status") == "detected"
        pending = channel.get("audio_loopback_status") == "pending"
        unavailable = channel.get("audio_loopback_status") == "unavailable"
        duration = bool(channel.get("playback_duration_confirmed"))
        if frame and audio and duration:
            channel["availability_status"] = "Видеокадр + аудиовыход + длительность подтверждены"
            self.iptv_status_lbl.setText("LibVLC выдал видеокадр, Windows WASAPI loopback зарегистрировал аудиосигнал, а непрерывное воспроизведение длилось не менее 5 секунд. Это ещё не заменяет ручную проверку слышимого звука.")
        elif frame and audio:
            channel["availability_status"] = "Видеокадр и аудиовыход подтверждены · проверяется длительность"
            self.iptv_status_lbl.setText("Кадр и системный аудиосигнал получены. Ожидается подтверждение непрерывного воспроизведения не менее 5 секунд.")
        elif frame and pending:
            channel["availability_status"] = "Видеокадр подтверждён · проверяется звук"
            self.iptv_status_lbl.setText("Видеокадр получен. Проверяем аудиовыход через WASAPI loopback.")
        elif frame:
            channel["availability_status"] = "Видеокадр подтверждён · звук не подтверждён"
            self.iptv_status_lbl.setText("Видеокадр получен. Аудиовыход через WASAPI loopback не подтверждён.")
        elif audio:
            channel["availability_status"] = "Аудиовыход подтверждён · кадр не подтверждён"
            self.iptv_status_lbl.setText("Аудиосигнал обнаружен на WASAPI loopback, но видеокадр не подтверждён.")
        elif pending:
            channel["availability_status"] = "LibVLC Playing · проверяется аудиовыход"
            self.iptv_status_lbl.setText("LibVLC сообщает Playing. Проверяем аудиовыход; видеокадр ещё не подтверждён.")
        elif unavailable:
            channel["availability_status"] = "Проверка аудиовыхода недоступна · кадр не подтверждён"
            self.iptv_status_lbl.setText("WASAPI loopback недоступен, видеокадр также не подтверждён.")
        else:
            channel["availability_status"] = "LibVLC Playing · кадр/звук/длительность не подтверждены"
            self.iptv_status_lbl.setText("LibVLC сообщает Playing, но подтверждения видеокадра, аудиовыхода и устойчивой длительности пока нет.")
        self._persist_iptv_channel_status(channel)
        self._refresh_iptv_lists()

    def _confirm_iptv_playback_duration(self, generation):
        if generation != self.iptv_playback_generation:
            return
        info = getattr(self.engine, "current_media_info", {}) or {}
        channel = self.iptv_current_channel
        if info.get("provider") != "IPTV" or not channel or not self.iptv_playing_since:
            return
        elapsed = max(0.0, time.monotonic() - self.iptv_playing_since)
        required = 5.0
        if not self.engine.is_playing():
            return
        if not _iptv_playback_duration_confirmed(elapsed, required):
            remaining_ms = max(50, int((required - elapsed) * 1000))
            QTimer.singleShot(
                remaining_ms,
                lambda token=generation: self._confirm_iptv_playback_duration(token),
            )
            return
        channel["playing_duration_seconds"] = round(elapsed, 2)
        channel["playback_duration_confirmed"] = True
        self._update_iptv_acceptance_status(channel)

    def _probe_iptv_video_frame(self):
        info = getattr(self.engine, "current_media_info", {}) or {}
        channel = self.iptv_current_channel
        if info.get("provider") != "IPTV" or not channel or self.engine.player is None:
            return
        path = ""
        try:
            player = self.engine.player
            if not player.has_vout():
                raise RuntimeError("LibVLC has no video output")
            width, height = player.video_get_size(0)
            if int(width) <= 0 or int(height) <= 0:
                raise RuntimeError("LibVLC has not reported decoded frame dimensions")
            fd, path = tempfile.mkstemp(prefix="krai_iptv_frame_", suffix=".png")
            os.close(fd)
            os.unlink(path)
            result = player.video_take_snapshot(0, path, 0, 0)
            if result != 0:
                raise RuntimeError(f"LibVLC snapshot returned {result}")
            channel_url = str(channel.get("url") or "")
            QTimer.singleShot(
                700,
                lambda p=path, u=channel_url, w=int(width), h=int(height):
                    self._finish_iptv_video_snapshot(p, u, w, h),
            )
            return
        except Exception:
            logger.info("IPTV frame verification unavailable", exc_info=True)
        if path and os.path.exists(path):
            try:
                os.unlink(path)
            except OSError:
                pass
        channel["video_frame_confirmed"] = False
        self._update_iptv_acceptance_status(channel)

    def _finish_iptv_video_snapshot(self, path, channel_url, width, height):
        channel = self.iptv_current_channel
        if not channel or str(channel.get("url") or "") != channel_url:
            if os.path.exists(path):
                try:
                    os.unlink(path)
                except OSError:
                    pass
            return
        snapshot = QImage(path) if os.path.isfile(path) else QImage()
        confirmed = not snapshot.isNull() and snapshot.width() > 0 and snapshot.height() > 0
        if os.path.exists(path):
            try:
                os.unlink(path)
            except OSError:
                pass
        channel["video_frame_confirmed"] = bool(confirmed)
        if confirmed:
            channel["video_frame_size"] = [int(width), int(height)]
        self._update_iptv_acceptance_status(channel)

    def _on_iptv_engine_error(self, message):
        info = getattr(self.engine, "current_media_info", {}) or {}
        if info.get("provider") != "IPTV":
            return
        detail = str(message or "")
        lowered = detail.casefold()
        if "401" in lowered or "unauthorized" in lowered or "authentication" in lowered:
            status = "Требует авторизации"
        elif "403" in lowered or "forbidden" in lowered:
            status = "Доступ запрещён · проверьте права/регион"
        elif any(token in lowered for token in ("timeout", "timed out", "connection reset", "network unreachable")):
            status = "Временно недоступен"
        elif any(token in lowered for token in ("codec", "demux", "format", "unsupported")):
            status = "Ошибка формата"
        else:
            status = "Не работает"
        channel = self.iptv_current_channel
        if channel:
            channel["availability_status"] = status
            channel["last_error"] = detail[:500]
            self._persist_iptv_channel_status(channel)
        if status in ("Требует авторизации", "Доступ запрещён · проверьте права/регион", "Ошибка формата"):
            self.iptv_reconnect_generation += 1
        self.iptv_status_lbl.setText("IPTV: " + status + ". " + detail[:300])
        self._refresh_iptv_lists()

    def _on_iptv_engine_state_changed(self, state):
        info = getattr(self.engine, "current_media_info", {}) or {}
        if info.get("provider") != "IPTV":
            return
        if state == "playing":
            channel = self.iptv_current_channel or {"name": info.get("title", "IPTV"), "url": self.engine.current_path, "tvg_id": info.get("tvg_id", "")}
            self.iptv_playback_generation += 1
            playback_generation = self.iptv_playback_generation
            self.iptv_playing_since = time.monotonic()
            channel["availability_status"] = "LibVLC Playing · проверяется устойчивость потока"
            channel["video_frame_confirmed"] = False
            channel["audio_loopback_status"] = "pending"
            channel["playback_duration_confirmed"] = False
            channel["playing_duration_seconds"] = 0.0
            QTimer.singleShot(
                5000,
                lambda token=playback_generation: self._confirm_iptv_playback_duration(token),
            )
            self.iptv_reconnect_attempt = 0
            self.iptv_reconnect_generation += 1
            channel.pop("last_error", None)
            self.iptv_library.record_play(channel)
            if self.db.get_setting("iptv_remember_last", "1") == "1":
                self.db.set_setting("iptv_last_channel", json.dumps(channel, ensure_ascii=False))
            self._persist_iptv_channel_status(channel)
            self._refresh_iptv_lists()
            self.iptv_status_lbl.setText("LibVLC подтвердил Playing. Проверяем видеокадр и системный аудиовыход.")
            QTimer.singleShot(2500, self._probe_iptv_video_frame)
            self._start_iptv_audio_probe()
        elif state == "error":
            self.iptv_playback_generation += 1
            self._stop_iptv_audio_probe()
            channel = self.iptv_current_channel
            if channel:
                if not channel.get("last_error"):
                    channel["availability_status"] = "Не работает"
                self._persist_iptv_channel_status(channel)
            self.iptv_status_lbl.setText("IPTV: LibVLC сообщил ошибку запуска.")
            self._refresh_iptv_lists()
            self._schedule_iptv_reconnect()
        elif state in ("stopped", "ended"):
            self.iptv_playback_generation += 1
            self._stop_iptv_audio_probe()
            self.iptv_reconnect_generation += 1
            if self.iptv_current_channel and not self.iptv_current_channel.get("playback_duration_confirmed"):
                self.iptv_current_channel["availability_status"] = "Поток завершился до подтверждения устойчивого воспроизведения"
                self._persist_iptv_channel_status(self.iptv_current_channel)
            self.iptv_status_lbl.setText("IPTV: воспроизведение завершилось или остановлено.")


    def toggle_iptv_fullscreen(self):
        if self._iptv_fullscreen:
            self.exit_iptv_fullscreen()
            return
        info = getattr(self.engine, "current_media_info", {}) or {}
        if info.get("provider") != "IPTV" or not self.engine.current_path:
            self.iptv_status_lbl.setText("Сначала запустите IPTV-канал.")
            return
        page = self._iptv_page
        surface = self.iptv_video_surface
        # Select the IPTV page before recording descendant visibility. QWidget.isVisible()
        # is false for every child when an ancestor page is hidden; isHidden() records
        # only explicit child visibility and prevents an empty page on restore.
        self.pages.setCurrentWidget(page)
        self._current_page_key = "iptv"
        self._log_fullscreen_geometry_snapshot("iptv-enter-before", surface, page)
        self._iptv_fullscreen_saved = {
            "maximized": self.isMaximized(),
            "right_margins": self._right_col_layout.getContentsMargins(),
            "right_spacing": self._right_col_layout.spacing(),
            "page_margins": self._iptv_page_layout.getContentsMargins(),
            "page_spacing": self._iptv_page_layout.spacing(),
            "surface_minimum": surface.minimumSize(),
            "surface_maximum": surface.maximumSize(),
            "chrome": [],
            "page_widgets": [],
        }
        chrome = [self.sidebar, self.page_header_lbl, self.scan_status_lbl,
                  self.search_input, self.sort_combo, self.transport_bar]
        for widget in chrome:
            self._iptv_fullscreen_saved["chrome"].append((widget, _fullscreen_widget_visible(widget)))
            widget.hide()
        for widget in page.findChildren(QWidget):
            if widget is surface:
                continue
            self._iptv_fullscreen_saved["page_widgets"].append((widget, _fullscreen_widget_visible(widget)))
            widget.hide()
        self._right_col_layout.setContentsMargins(0, 0, 0, 0)
        self._right_col_layout.setSpacing(0)
        self._iptv_page_layout.setContentsMargins(0, 0, 0, 0)
        self._iptv_page_layout.setSpacing(0)
        surface.setMinimumSize(0, 0)
        surface.setMaximumSize(16777215, 16777215)
        self._iptv_fullscreen = True
        self.showFullScreen()
        surface.show()
        surface.raise_()
        self._schedule_iptv_fullscreen_layout_sync(force=True)
        window = FullscreenWindow(
            self.exit_fullscreen, self.handle_media_key,
            parent=self, transparent_overlay=True,
        )
        self._iptv_fullscreen_window = window
        target_screen = self.screen()
        window.setGeometry(target_screen.geometry() if target_screen else self.geometry())
        panel = QFrame()
        panel.setObjectName("IPTVFullscreenControls")
        panel.setStyleSheet("""
            QFrame#IPTVFullscreenControls {
                background: rgba(15, 21, 27, 238);
                border-top: 1px solid rgba(220, 232, 241, .42);
                border-radius: 12px;
            }
            QFrame#IPTVFullscreenControls QLabel { color:#F1F5F8; background:transparent; border:none; font-weight:700; }
            QFrame#IPTVFullscreenControls QPushButton {
                color:#F1F5F8; background:rgba(150,166,180,.22);
                border:1px solid rgba(235,244,250,.34); border-radius:9px;
                padding:8px 14px; min-height:28px; font-weight:700;
            }
            QFrame#IPTVFullscreenControls QPushButton:hover { background:rgba(190,205,216,.34); }
        """)
        row = QHBoxLayout(panel)
        row.setContentsMargins(18, 8, 18, 8)
        self.iptv_fullscreen_title = QLabel(str(info.get("title") or "IPTV"))
        row.addWidget(self.iptv_fullscreen_title, 1)
        previous = QPushButton("◀ Канал")
        previous.clicked.connect(lambda: self._step_iptv_channel(-1))
        row.addWidget(previous)
        play_pause = QPushButton("Пауза / Продолжить")
        play_pause.clicked.connect(self.engine.toggle_play_pause)
        row.addWidget(play_pause)
        following = QPushButton("Канал ▶")
        following.clicked.connect(lambda: self._step_iptv_channel(1))
        row.addWidget(following)
        stop = QPushButton("Стоп")
        stop.clicked.connect(self.engine.stop)
        row.addWidget(stop)
        close = QPushButton("Выйти · Esc")
        close.clicked.connect(self.exit_fullscreen)
        row.addWidget(close)
        window.set_controls_overlay(panel)
        self._iptv_fullscreen_controls = panel
        window.show()
        window.start_mouse_tracking()
        self.raise_()
        self.activateWindow()
        self._log_fullscreen_geometry_snapshot("iptv-enter-after", surface, page)

    def exit_iptv_fullscreen(self):
        if not self._iptv_fullscreen:
            return
        surface = self.iptv_video_surface
        self._log_fullscreen_geometry_snapshot(
            "iptv-exit-before", surface, self._iptv_page
        )
        self._iptv_fullscreen = False
        window = getattr(self, "_iptv_fullscreen_window", None)
        if window is not None:
            window.stop_mouse_tracking()
            window.hide()
            window.deleteLater()
        self._iptv_fullscreen_window = None
        controls = getattr(self, "_iptv_fullscreen_controls", None)
        if controls is not None:
            controls.hide()
            controls.deleteLater()
        self._iptv_fullscreen_controls = None
        saved = getattr(self, "_iptv_fullscreen_saved", None) or {}
        self._right_col_layout.setContentsMargins(*saved.get("right_margins", (20, 16, 20, 12)))
        self._right_col_layout.setSpacing(saved.get("right_spacing", 14))
        self._iptv_page_layout.setContentsMargins(*saved.get("page_margins", (0, 0, 0, 0)))
        self._iptv_page_layout.setSpacing(saved.get("page_spacing", 8))
        surface = self.iptv_video_surface
        surface.setMinimumSize(saved.get("surface_minimum", QSize(0, 220)))
        surface.setMaximumSize(saved.get("surface_maximum", QSize(16777215, 16777215)))
        for widget, was_visible in saved.get("page_widgets", []):
            widget.setVisible(bool(was_visible))
        for widget, was_visible in saved.get("chrome", []):
            widget.setVisible(bool(was_visible))
        if saved.get("maximized", False):
            self.showMaximized()
        else:
            self.showNormal()
        self._iptv_fullscreen_saved = None
        surface.show()
        self._schedule_iptv_fullscreen_layout_sync(force=True)
        self.raise_()
        self.activateWindow()
        self._log_fullscreen_geometry_snapshot(
            "iptv-exit-queued", surface, self._iptv_page
        )

    def _schedule_iptv_fullscreen_layout_sync(self, force=False):
        """Reflow IPTV after the native window-state transition, then bind LibVLC."""
        self._iptv_layout_sync_generation = int(
            getattr(self, "_iptv_layout_sync_generation", 0)
        ) + 1
        self._iptv_layout_sync_pending = True
        generation = self._iptv_layout_sync_generation
        QTimer.singleShot(
            0,
            lambda token=generation, rebind=bool(force):
                self._sync_iptv_fullscreen_layout(token, force=rebind),
        )
        return generation

    def _sync_iptv_fullscreen_layout(self, generation=None, force=False):
        if (
            generation is not None
            and generation != getattr(self, "_iptv_layout_sync_generation", 0)
        ):
            return False
        self._iptv_layout_sync_pending = False
        if getattr(self, "_shutdown_requested", False) or self._current_page_key != "iptv":
            return False
        page = self._iptv_page
        surface = self.iptv_video_surface
        for owner in (
            self.centralWidget(), self.main_content,
            getattr(self, "_right_col_layout", None), self.pages, page,
        ):
            layout = owner if hasattr(owner, "activate") else (
                owner.layout() if owner is not None else None
            )
            if layout is not None:
                layout.activate()
        surface.updateGeometry()
        if not surface.isVisible():
            surface.show()
        surface.raise_()
        bound = self._bind_iptv_video_output(force=force)
        self._log_fullscreen_geometry_snapshot(
            "iptv-layout-settled", surface, page
        )
        return bool(bound)

    def _step_iptv_channel(self, direction):
        enabled_ids = {str(item.get("id")) for item in self.iptv_library.sources() if item.get("enabled", True)}
        channels = [item for item in self.iptv_channels if not item.get("source_id") or str(item.get("source_id")) in enabled_ids]
        if not channels:
            return
        current_url = str((self.iptv_current_channel or {}).get("url") or self.engine.current_path)
        index = next((i for i, item in enumerate(channels) if str(item.get("url") or "") == current_url), -1)
        next_index = (index + int(direction)) % len(channels)
        channel = channels[next_index]
        self._play_iptv_channel(channel)
        for row in range(self.iptv_channel_list.count()):
            item = self.iptv_channel_list.item(row)
            data = item.data(Qt.UserRole) or {}
            if str(data.get("url") or "") == str(channel.get("url") or ""):
                self.iptv_channel_list.setCurrentRow(row)
                break

    def _radio_current_list(self):
        index = self.radio_tabs.currentIndex()
        if index == 1:
            return self.radio_favorites_list
        if index == 2:
            return self.radio_history_list
        return self.radio_results_list

    def _refresh_radio_library_lists(self):
        if not hasattr(self, "radio_favorites_list"):
            return
        for widget, stations in (
            (self.radio_favorites_list, self.radio_library.favorites()),
            (self.radio_history_list, self.radio_library.history()),
        ):
            widget.clear()
            for station in stations:
                label = _radio_station_row_text(station)
                item = QListWidgetItem(label)
                item.setToolTip(label.replace("\n", "  ·  "))
                item.setSizeHint(QSize(0, 68))
                item.setData(Qt.UserRole, station)
                widget.addItem(item)

    def _play_radio_library_item(self, item):
        station = item.data(Qt.UserRole) if item is not None else None
        if station:
            self._play_radio_station(station)

    def toggle_radio_favorite(self):
        station = self._selected_radio_station()
        if not station:
            return
        is_favorite = self.radio_library.toggle_favorite(station)
        self._refresh_radio_library_lists()
        self._on_radio_selection_changed()
        self.radio_status_lbl.setText(
            "Станция добавлена в избранное." if is_favorite
            else "Станция удалена из избранного."
        )

    def remove_selected_radio_favorite(self):
        station = self.radio_favorites_list.currentItem()
        station = station.data(Qt.UserRole) if station is not None else None
        station_uuid = str((station or {}).get("station_uuid") or "")
        if station_uuid and self.radio_library.remove_favorite(station_uuid):
            self._refresh_radio_library_lists()
            self._on_radio_selection_changed()
            self.radio_status_lbl.setText("Станция удалена из избранного.")

    def start_radio_search(self):
        if self._shutdown_requested:
            return
        if self.radio_worker is not None and self.radio_worker.isRunning():
            self.radio_status_lbl.setText("Предыдущий поиск ещё выполняется.")
            return
        self.radio_search_button.setEnabled(False)
        self.radio_status_lbl.setText("Ищем станции в Radio Browser…")
        worker = RadioSearchWorker(
            self.radio_provider,
            name=self.radio_search_input.text().strip(),
            country=self.radio_country_input.text().strip(),
            language=self.radio_language_input.text().strip(),
            tag=self.radio_tag_input.text().strip(),
            parent=self,
            state=self.radio_city_input.text().strip(),
        )
        worker.results_ready.connect(self._on_radio_results_ready)
        worker.finished.connect(self._on_radio_search_finished)
        self.radio_worker = worker
        worker.start()

    def _on_radio_results_ready(self, stations: list, error: str):
        if self._shutdown_requested:
            return
        self.radio_stations = list(stations or [])
        self.radio_results_list.clear()
        for station in self.radio_stations:
            label = _radio_station_row_text(station)
            item = QListWidgetItem(label)
            item.setToolTip(label.replace("\n", "  ·  "))
            item.setSizeHint(QSize(0, 68))
            item.setData(Qt.UserRole, station)
            self.radio_results_list.addItem(item)
            icon_url = str(station.get("artwork_url") or "")
            if icon_url.startswith(("https://", "http://")):
                self._load_radio_artwork(item, icon_url)
        self.radio_status_lbl.setText(
            f"Найдено станций: {len(self.radio_stations)}" +
            (f"\nОшибка: {error}" if error else "")
        )
        if self.radio_stations:
            self.radio_results_list.setCurrentRow(0)

    def _load_radio_artwork(self, item: QListWidgetItem, url: str):
        request = QNetworkRequest(QUrl(url))
        request.setRawHeader(b"User-Agent", b"KRAI-PLAYER/1.0")
        request.setTransferTimeout(6000)
        reply = self._online_artwork_manager.get(request)
        reply.setReadBufferSize(2 * 1024 * 1024)
        state = {"item": item, "data": bytearray()}
        self._radio_artwork_replies[reply] = state
        reply.readyRead.connect(
            lambda current=reply: self._consume_radio_artwork(current)
        )
        reply.finished.connect(
            lambda current=reply: self._finish_radio_artwork(current)
        )

    def _consume_radio_artwork(self, reply):
        state = self._radio_artwork_replies.get(reply)
        if state is None:
            return
        state["data"].extend(bytes(reply.readAll()))
        if len(state["data"]) > 2 * 1024 * 1024:
            reply.abort()

    def _finish_radio_artwork(self, reply):
        state = self._radio_artwork_replies.pop(reply, None)
        try:
            if state is None or reply.error():
                return
            state["data"].extend(bytes(reply.readAll()))
            pixmap = QPixmap()
            if pixmap.loadFromData(bytes(state["data"])):
                item = state["item"]
                if item.listWidget() is self.radio_results_list:
                    item.setIcon(QIcon(pixmap.scaled(
                        48, 48, Qt.KeepAspectRatio, Qt.SmoothTransformation
                    )))
        except RuntimeError:
            logger.debug("Discarding radio favicon for a removed station row")
        finally:
            reply.deleteLater()

    def _on_radio_search_finished(self):
        self.radio_search_button.setEnabled(True)
        self.radio_worker = None

    def _selected_radio_station(self) -> dict | None:
        widget = self._radio_current_list()
        item = widget.currentItem() if widget is not None else None
        return item.data(Qt.UserRole) if item is not None else None

    def _on_radio_selection_changed(self):
        station = self._selected_radio_station()
        playable = bool(
            station and str(station.get("stream_url") or "").startswith(("http://", "https://"))
        )
        station_uuid = str((station or {}).get("station_uuid") or "")
        current_station = getattr(self, "current_radio_station", None) or {}
        current_station_uuid = str(current_station.get("station_uuid") or "")
        radio_is_playing = bool(self.radio_now_playing_lbl.property("playing"))
        is_current_playing = bool(
            station_uuid
            and radio_is_playing
            and station_uuid == current_station_uuid
        ) if station else False
        self.radio_play_button.setText("В эфире" if is_current_playing else "Слушать")
        self.radio_play_button.setProperty("playing", is_current_playing)
        self.radio_play_button.style().unpolish(self.radio_play_button)
        self.radio_play_button.style().polish(self.radio_play_button)
        self.radio_play_button.setEnabled(playable and not is_current_playing)
        self.radio_stop_button.setEnabled(radio_is_playing)
        homepage = str((station or {}).get("source_url") or "")
        self.radio_open_button.setEnabled(homepage.startswith(("http://", "https://")))
        is_favorite = bool(station_uuid and self.radio_library.is_favorite(station_uuid))
        in_favorites = self.radio_tabs.currentIndex() == 1

        self.radio_favorite_button.setText(
            "Убрать" if is_favorite else "В избранное"
        )
        self.radio_favorite_button.setIcon(
            make_premium_icon("favorite-active" if is_favorite else "favorite")
        )
        self.radio_favorite_button.setVisible(not (in_favorites and is_favorite))
        self.radio_favorite_button.setEnabled(bool(station))
        self.radio_remove_favorite_button.setVisible(in_favorites and is_favorite)
        self.radio_remove_favorite_button.setEnabled(in_favorites and is_favorite)
        self.radio_clear_history_button.setEnabled(bool(self.radio_library.history()))

        if not station:
            self.radio_details_lbl.setText("Выберите радиостанцию")
            return

        details = [
            str(station.get("title") or "Без названия"),
            "Страна: " + str(station.get("country") or "не указана"),
            "Город / регион: " + str(station.get("state") or "не указан"),
            "Язык: " + str(station.get("language") or "не указан"),
            "Жанры: " + str(station.get("tags") or "не указаны"),
            "Формат: " + str(station.get("codec") or "неизвестен"),
            "Битрейт: " + (str(station.get("bitrate")) + " кбит/с" if station.get("bitrate") else "неизвестен"),
        ]
        self.radio_details_lbl.setText("  |  ".join(details))

    def play_selected_radio_station(self):
        self._play_radio_station(self._selected_radio_station())

    def _play_radio_station(self, station: dict | None):
        if not station:
            return
        stream_url = str(station.get("stream_url") or "").strip()
        if not stream_url.startswith(("http://", "https://")):
            NeonToast(self, "У станции отсутствует корректный HTTP(S)-поток", is_error=True)
            return
        # Reuse the one application-wide LibVLC engine; no provider-specific
        # player or media backend is created.
        self.switch_page("radio", restore_playback=False)
        # Keep the music queue intact: radio is a separate live source, not a
        # one-item song queue. Selecting a station explicitly replaces audio,
        # but browsing tabs never mutates the saved song queue.
        self.current_radio_station = dict(station)
        self._radio_reconnect_attempt = 0
        self._radio_reconnect_enabled = True
        self._radio_reconnect_pending = False
        media_info = {
            "title": str(station.get("title") or "Internet radio"),
            "artist": str(station.get("country") or "Radio Browser"),
            "album": str(station.get("tags") or "Интернет-радио"),
            "media_type": "audio",
            "is_online": True,
            "provider": "Radio Browser",
            "track_id": str(station.get("station_uuid") or ""),
            "station_uuid": str(station.get("station_uuid") or ""),
            "source_url": str(station.get("source_url") or ""),
            "stream_url": stream_url,
            "duration_ms": 0,
        }
        self.engine.load_and_play(stream_url, media_info, resume_ms=0)
        # Keep playback orchestration usable before the radio page is built;
        # UI feedback is optional, the shared LibVLC load is not.
        now_playing_label = getattr(self, "radio_now_playing_lbl", None)
        if now_playing_label is not None:
            self._set_radio_playing_state(False)
            now_playing_label.setText(
                "Подключаемся к станции: " + media_info["title"]
            )
        status_label = getattr(self, "radio_status_lbl", None)
        if status_label is not None:
            status_label.setText(
                "Подключаемся к потоку через LibVLC: " + media_info["title"]
            )

    def open_selected_radio_homepage(self):
        station = self._selected_radio_station()
        url = str((station or {}).get("source_url") or "")
        if url.startswith(("http://", "https://")):
            QDesktopServices.openUrl(QUrl(url))

    def clear_radio_history(self):
        removed = self.radio_library.clear_history()
        self._refresh_radio_library_lists()
        self.radio_history_list.clearSelection()
        self._on_radio_selection_changed()
        self.radio_status_lbl.setText(
            "История прослушивания очищена."
            if removed else "История уже пуста."
        )

    def check_radio_connection(self):
        self.radio_check_button.setEnabled(False)
        self.radio_status_lbl.setText("Проверяем доступность каталога Radio Browser…")
        worker = RadioSearchWorker(self.radio_provider, parent=self)
        worker.results_ready.connect(
            lambda stations, error: self.radio_status_lbl.setText(
                f"Radio Browser доступен. Пример станций: {len(stations)}"
                if not error else "Radio Browser: " + error
            )
        )
        worker.finished.connect(lambda: self.radio_check_button.setEnabled(True))
        self._radio_check_worker = worker
        worker.start()

    def _build_online_page(self) -> QWidget:
        """Keep global search and discovery as internal sections of Online Music."""
        tabs = QTabWidget()
        tabs.setObjectName("OnlineMusicTabs")
        tabs.setDocumentMode(True)
        tabs.addTab(self._build_online_search_page(), "Глобальный поиск")
        tabs.addTab(self._build_discovery_page(), "Discovery")
        return tabs

    def _build_discovery_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("MusicDiscoveryPage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        seed_grid = QGridLayout()
        self.discovery_artist_input = QLineEdit()
        self.discovery_artist_input.setPlaceholderText("Исполнитель (например, Emin)")
        self.discovery_track_input = QLineEdit()
        self.discovery_track_input.setPlaceholderText("Композиция (например, Камин)")
        seed_grid.addWidget(QLabel("Исполнитель"), 0, 0)
        seed_grid.addWidget(self.discovery_artist_input, 0, 1)
        seed_grid.addWidget(QLabel("Композиция"), 1, 0)
        seed_grid.addWidget(self.discovery_track_input, 1, 1)
        layout.addLayout(seed_grid)

        taxonomy_row = QHBoxLayout()
        self.discovery_genre_combo = QComboBox()
        self.discovery_genre_combo.addItems(genre_names(self.custom_music_genres))
        self.discovery_mood_combo = QComboBox()
        self.discovery_mood_combo.addItems(list(MOOD_TAGS))
        self.discovery_custom_genre_input = QLineEdit()
        self.discovery_custom_genre_input.setPlaceholderText("Новый жанр")
        add_genre_btn = QPushButton("+ Жанр")
        add_genre_btn.clicked.connect(self.add_discovery_genre)
        taxonomy_row.addWidget(self.discovery_genre_combo, 2)
        taxonomy_row.addWidget(self.discovery_mood_combo, 2)
        taxonomy_row.addWidget(self.discovery_custom_genre_input, 2)
        taxonomy_row.addWidget(add_genre_btn)
        layout.addLayout(taxonomy_row)

        actions = QGridLayout()
        buttons = (
            ("Похожие композиции", "similar_tracks"),
            ("Похожие исполнители", "similar_artists"),
            ("Альбомы исполнителя", "top_albums"),
            ("Музыка по жанру", "genre"),
            ("Музыка по настроению", "mood"),
            ("Поиск альбомов", "album_search"),
        )
        for index, (label, mode) in enumerate(buttons):
            button = QPushButton(label)
            button.setProperty("class", "GlassButton")
            button.clicked.connect(lambda checked=False, current=mode: self.start_discovery(current))
            actions.addWidget(button, index // 3, index % 3)
        layout.addLayout(actions)

        self.discovery_status_lbl = QLabel(
            "Рекомендации Last.fm основаны на данных и тегах сервиса. "
            "Это метаданные, а не аудиопотоки; для работы требуется Last.fm API key."
        )
        self.discovery_status_lbl.setWordWrap(True)
        self.discovery_status_lbl.setStyleSheet("color: #AEBBC6; font-size: 11px;")
        layout.addWidget(self.discovery_status_lbl)

        self.discovery_results_list = QListWidget()
        self.discovery_results_list.setObjectName("DiscoveryResults")
        self.discovery_results_list.setIconSize(QSize(48, 48))
        self.discovery_results_list.itemDoubleClicked.connect(
            lambda _item: self.open_selected_discovery_source()
        )
        layout.addWidget(self.discovery_results_list, 1)

        result_actions = QHBoxLayout()
        self.discovery_open_button = QPushButton("Открыть страницу результата")
        self.discovery_open_button.setEnabled(False)
        self.discovery_open_button.clicked.connect(self.open_selected_discovery_source)
        result_actions.addWidget(self.discovery_open_button)
        result_actions.addStretch()
        layout.addLayout(result_actions)
        self.discovery_results_list.currentItemChanged.connect(
            lambda _current, _previous: self.discovery_open_button.setEnabled(
                bool(self._selected_discovery_result())
            )
        )
        return page

    def add_discovery_genre(self):
        value = self.discovery_custom_genre_input.text().strip()
        if not value:
            return
        self.custom_music_genres = add_custom_genre(self.custom_music_genres, value)
        self.db.set_setting("custom_music_genres", json.dumps(
            self.custom_music_genres, ensure_ascii=False
        ))
        self.discovery_genre_combo.clear()
        self.discovery_genre_combo.addItems(genre_names(self.custom_music_genres))
        index = self.discovery_genre_combo.findText(value)
        if index >= 0:
            self.discovery_genre_combo.setCurrentIndex(index)
        self.discovery_custom_genre_input.clear()
        NeonToast(self, f"Жанр добавлен: {value}")

    def start_discovery(self, mode: str):
        if self._shutdown_requested:
            return
        if self.discovery_worker is not None and self.discovery_worker.isRunning():
            self.discovery_status_lbl.setText("Предыдущий запрос Discovery ещё выполняется.")
            return
        artist = self.discovery_artist_input.text().strip()
        track = self.discovery_track_input.text().strip()
        if mode in ("similar_tracks",) and (not artist or not track):
            self.discovery_status_lbl.setText("Для похожих композиций укажите исполнителя и трек.")
            return
        if mode in ("similar_artists", "top_albums") and not artist:
            self.discovery_status_lbl.setText("Для этого поиска укажите исполнителя.")
            return
        if mode == "genre":
            genre = self.discovery_genre_combo.currentText()
            tags = genre_tags(genre)
            tag = tags[0] if tags else genre
            values = {"tag": tag}
            description = f"жанровому тегу Last.fm «{tag}»"
        elif mode == "mood":
            mood = self.discovery_mood_combo.currentText()
            tag = MOOD_TAGS.get(mood, "")
            values = {"tag": tag}
            description = f"тегу настроения Last.fm «{tag}»"
        elif mode == "album_search":
            values = {"query": track or artist}
            if not values["query"]:
                self.discovery_status_lbl.setText("Введите название альбома или исполнителя.")
                return
            description = "поиску альбомов Last.fm"
        else:
            values = {"artist": artist, "track": track}
            description = "рекомендациям Last.fm"
        provider = self.online_providers.get("Last.fm")
        if provider is None:
            self.discovery_status_lbl.setText("Провайдер Last.fm не зарегистрирован.")
            return
        self.discovery_status_lbl.setText(f"Получаем результаты по {description}…")
        self.discovery_results_list.clear()
        worker = DiscoveryWorker(provider, mode, values, self)
        worker.results_ready.connect(self._on_discovery_results_ready)
        worker.finished.connect(self._on_discovery_finished)
        self.discovery_worker = worker
        worker.start()

    def _on_discovery_results_ready(self, items: list, error: str, mode: str):
        if self._shutdown_requested:
            return
        self.discovery_results_list.clear()
        for data in items or []:
            if not isinstance(data, dict):
                continue
            name = str(data.get("title") or data.get("name") or "Без названия")
            artist = str(data.get("artist") or "")
            kind = str(data.get("kind") or ("track" if data.get("title") else "metadata"))
            score = data.get("match")
            suffix = f" · совпадение {float(score) * 100:.0f}%" if isinstance(score, (int, float)) else ""
            label = f"{name}" + (f" — {artist}" if artist else "") + suffix
            if data.get("stream_url"):
                label += " · поток предоставлен источником"
            else:
                label += " · только метаданные"
            row = QListWidgetItem(label)
            row.setData(Qt.UserRole, data)
            row.setToolTip(label)
            self.discovery_results_list.addItem(row)
        if error:
            self.discovery_status_lbl.setText(
                f"Discovery: ошибка Last.fm — {error}. Проверьте API key и доступность сервиса."
            )
        else:
            self.discovery_status_lbl.setText(
                f"Last.fm: найдено {len(items)} результатов. "
                "Совпадения и жанровые/настроенческие подборки основаны на тегах сервиса; "
                "результаты без stream URL нельзя воспроизводить внутри KRAI."
            )

    def _on_discovery_finished(self):
        self.discovery_worker = None

    def _selected_discovery_result(self) -> dict | None:
        item = self.discovery_results_list.currentItem()
        return item.data(Qt.UserRole) if item is not None else None

    def open_selected_discovery_source(self):
        result = self._selected_discovery_result()
        url = str((result or {}).get("source_url") or "")
        if url.startswith(("https://", "http://")):
            QDesktopServices.openUrl(QUrl(url))

    def _build_settings_page(self) -> QWidget:
        page = QScrollArea()
        page.setObjectName("SettingsScrollArea")
        page.setWidgetResizable(True)
        page.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        lay = QVBoxLayout(content)
        panel = QFrame()
        panel.setProperty("class", "GlassPanel")
        pl = QVBoxLayout(panel)
        pl.setSpacing(14)

        online_keys_title = QLabel("ОНЛАЙН-ИСТОЧНИКИ")
        online_keys_title.setStyleSheet(
            "color: #DCE6ED; font-size: 12px; font-weight: 800; letter-spacing: 1px;"
        )
        pl.addWidget(online_keys_title)
        online_keys_hint = QLabel(
            "Ключи хранятся в системном хранилище учётных данных Windows, "
            "а не в базе KRAI PLAYER, исходниках или EXE. Пустое поле не меняет сохранённый ключ."
        )
        online_keys_hint.setWordWrap(True)
        online_keys_hint.setStyleSheet("color: #AEBBC6; font-size: 10px;")
        pl.addWidget(online_keys_hint)
        self.online_credential_edits = {}
        online_keys_grid = QGridLayout()
        online_key_fields = (
            ("Audius API key (необязательно)", "audius_api_key"),
            ("Jamendo Client ID", "jamendo_client_id"),
            ("Last.fm API key", "lastfm_api_key"),
            ("SoundCloud Client ID", "soundcloud_client_id"),
            ("SoundCloud Client Secret", "soundcloud_client_secret"),
        )
        for row_index, (label_text, key_name) in enumerate(online_key_fields):
            field_label = QLabel(label_text)
            edit = QLineEdit()
            edit.setEchoMode(QLineEdit.EchoMode.Password)
            edit.setPlaceholderText(
                "Ключ сохранён — введите новый для замены"
                if self.online_credential_store.get(key_name)
                else "Не настроен"
            )
            edit.setClearButtonEnabled(True)
            self.online_credential_edits[key_name] = edit
            online_keys_grid.addWidget(field_label, row_index, 0)
            online_keys_grid.addWidget(edit, row_index, 1)
        pl.addLayout(online_keys_grid)

        provider_toggle_title = QLabel("ВКЛЮЧЁННЫЕ КАТАЛОГИ")
        provider_toggle_title.setStyleSheet(
            "color: #DCE6ED; font-size: 10px; font-weight: 800; letter-spacing: 1px;"
        )
        pl.addWidget(provider_toggle_title)
        self.online_provider_checkboxes = {}
        provider_toggle_grid = QGridLayout()
        for provider_index, (provider_name, provider) in enumerate(self.online_providers.items()):
            checkbox = QCheckBox(provider_name)
            checkbox.setChecked(self.online_provider_enabled.get(provider_name, True))
            if (
                provider_name == "SoundCloud"
                and not getattr(provider, "aggregation_approved", False)
            ):
                checkbox.setChecked(False)
                checkbox.setEnabled(False)
                checkbox.setToolTip(
                    "Нельзя включить без отдельного письменного разрешения SoundCloud на агрегированное воспроизведение."
                )
            checkbox.toggled.connect(
                lambda enabled, name=provider_name: self.set_online_provider_enabled(name, enabled)
            )
            self.online_provider_checkboxes[provider_name] = checkbox
            provider_toggle_grid.addWidget(checkbox, provider_index // 3, provider_index % 3)
        pl.addLayout(provider_toggle_grid)
        radio_source_row = QHBoxLayout()
        radio_source_label = QLabel("Radio Browser · публичный каталог, без API-ключа")
        radio_source_label.setStyleSheet("color: #AEBBC6; font-size: 10px;")
        radio_test_btn = QPushButton("Проверить Radio Browser")
        radio_test_btn.setProperty("class", "GlassButton")
        radio_test_btn.clicked.connect(self.check_radio_connection)
        radio_source_row.addWidget(radio_source_label, 1)
        radio_source_row.addWidget(radio_test_btn)
        pl.addLayout(radio_source_row)
        test_online_btn = QPushButton("Проверить включённые источники")
        test_online_btn.setProperty("class", "GlassButton")
        test_online_btn.clicked.connect(self.test_online_connections)
        pl.addWidget(test_online_btn)

        online_key_actions = QHBoxLayout()
        save_online_keys_btn = QPushButton("Сохранить ключи")
        save_online_keys_btn.setProperty("class", "GlassButton")
        save_online_keys_btn.clicked.connect(self.save_online_credentials)
        clear_online_keys_btn = QPushButton("Удалить ключи")
        clear_online_keys_btn.setProperty("class", "GlassButton")
        clear_online_keys_btn.clicked.connect(self.clear_online_credentials)
        online_key_actions.addWidget(save_online_keys_btn)
        online_key_actions.addWidget(clear_online_keys_btn)
        online_key_actions.addStretch()
        pl.addLayout(online_key_actions)
        self.online_credentials_status_lbl = QLabel("")
        self.online_credentials_status_lbl.setWordWrap(True)
        self.online_credentials_status_lbl.setStyleSheet("color: #AEBBC6; font-size: 10px;")
        pl.addWidget(self.online_credentials_status_lbl)

        self.chk_resume = QCheckBox("Запоминать позицию воспроизведения музыки и видео")
        self.chk_resume.setChecked(self.db.get_setting("resume_playback", "1") == "1")
        self.chk_resume.toggled.connect(lambda v: self.db.set_setting("resume_playback", "1" if v else "0"))
        pl.addWidget(self.chk_resume)

        self.chk_auto_next_episode = QCheckBox("Автоматически запускать следующую серию")
        self.chk_auto_next_episode.setChecked(self.db.get_setting("auto_next_episode", "0") == "1")
        self.chk_auto_next_episode.toggled.connect(
            lambda v: self.db.set_setting("auto_next_episode", "1" if v else "0")
        )
        self.chk_auto_next_episode.setToolTip(
            "После завершения видео запускает следующий элемент видеопоследовательности в очереди."
        )
        pl.addWidget(self.chk_auto_next_episode)

        resume_choice_row = QHBoxLayout()
        resume_choice_label = QLabel("При повторном открытии файла:")
        resume_choice_row.addWidget(resume_choice_label)
        self.resume_behavior_combo = QComboBox()
        self.resume_behavior_combo.addItem("Всегда спрашивать", "ask")
        self.resume_behavior_combo.addItem("Всегда продолжать с места остановки", "resume")
        self.resume_behavior_combo.addItem("Всегда начинать сначала", "start")
        saved_resume_behavior = self.db.get_setting("resume_behavior", "ask")
        resume_index = self.resume_behavior_combo.findData(saved_resume_behavior)
        self.resume_behavior_combo.setCurrentIndex(resume_index if resume_index >= 0 else 0)
        self.resume_behavior_combo.currentIndexChanged.connect(
            lambda _index: self.db.set_setting(
                "resume_behavior",
                str(self.resume_behavior_combo.currentData() or "ask"),
            )
        )
        resume_choice_row.addWidget(self.resume_behavior_combo, 1)
        pl.addLayout(resume_choice_row)

        self.chk_autoscan = QCheckBox("Автоматически сканировать отслеживаемые папки при запуске")
        self.chk_autoscan.setChecked(self.db.get_setting("auto_scan_on_start", "1") == "1")
        self.chk_autoscan.toggled.connect(lambda v: self.db.set_setting("auto_scan_on_start", "1" if v else "0"))
        pl.addWidget(self.chk_autoscan)

        crossfade_enabled = self.db.get_setting("crossfade_enabled", "0") == "1"
        crossfade_row = QHBoxLayout()
        self.crossfade_icon_btn = PremiumIconButton("crossfade")
        self.crossfade_icon_btn.setProperty("class", "TransportBtn")
        self.crossfade_icon_btn.setFixedSize(44, 44)
        self.crossfade_icon_btn.setCheckable(True)
        self.crossfade_icon_btn.setChecked(crossfade_enabled)
        self.crossfade_icon_btn.setToolTip("Включить или выключить Crossfade")
        crossfade_row.addWidget(self.crossfade_icon_btn)

        self.chk_crossfade = QCheckBox("Плавный переход между песнями")
        self.chk_crossfade.setChecked(crossfade_enabled)
        self.chk_crossfade.setToolTip(
            "Следующая песня начнёт звучать до завершения текущей — с наложением двух треков."
        )
        self.chk_crossfade.toggled.connect(self.on_crossfade_enabled_changed)
        self.crossfade_icon_btn.clicked.connect(
            lambda checked: self.chk_crossfade.setChecked(checked)
        )
        crossfade_row.addWidget(self.chk_crossfade)
        crossfade_row.addStretch()
        pl.addLayout(crossfade_row)

        crossfade_duration_row = QHBoxLayout()
        crossfade_duration_row.addWidget(QLabel("Длительность перехода:"))
        self.crossfade_duration_slider = QSlider(Qt.Horizontal)
        self.crossfade_duration_slider.setRange(1, 12)
        self.crossfade_duration_slider.setMinimumWidth(100)
        self.crossfade_duration_slider.setMaximumWidth(220)
        self.crossfade_duration_slider.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        saved_crossfade_duration = int(self.db.get_setting("crossfade_duration", "4"))
        saved_crossfade_duration = max(1, min(12, saved_crossfade_duration))
        self.crossfade_duration_slider.setValue(saved_crossfade_duration)
        self.crossfade_duration_slider.setEnabled(crossfade_enabled)
        self.crossfade_duration_lbl = QLabel(f"{saved_crossfade_duration} сек.")
        self.crossfade_duration_slider.valueChanged.connect(
            self.on_crossfade_duration_changed
        )
        crossfade_duration_row.addWidget(self.crossfade_duration_slider)
        crossfade_duration_row.addWidget(self.crossfade_duration_lbl)
        crossfade_duration_row.addStretch()
        pl.addLayout(crossfade_duration_row)

        crossfade_profile_row = QHBoxLayout()
        crossfade_profile_row.addWidget(QLabel("Профиль перехода:"))
        self.crossfade_profile_combo = QComboBox()
        self.crossfade_profile_combo.addItem("Мягкий", "soft")
        self.crossfade_profile_combo.addItem("Стандартный", "standard")
        self.crossfade_profile_combo.addItem("DJ", "dj")
        saved_crossfade_profile = self.db.get_setting("crossfade_profile", "standard")
        saved_profile_index = self.crossfade_profile_combo.findData(saved_crossfade_profile)
        self.crossfade_profile_combo.setCurrentIndex(
            saved_profile_index if saved_profile_index >= 0 else 1
        )
        self.crossfade_profile_combo.setEnabled(crossfade_enabled)
        self.crossfade_profile_combo.currentIndexChanged.connect(
            self.on_crossfade_profile_changed
        )
        crossfade_profile_row.addWidget(self.crossfade_profile_combo)
        crossfade_profile_row.addStretch()
        pl.addLayout(crossfade_profile_row)

        crossfade_hint = QLabel(
            "Треки накладываются друг на друга: один плавно затихает, второй набирает громкость."
        )
        crossfade_hint.setStyleSheet("color: #AEBBC6; font-size: 11px;")
        pl.addWidget(crossfade_hint)

        palette_row = QHBoxLayout()
        palette_row.addWidget(QLabel("Цветовая палитра:"))
        self.palette_combo = QComboBox()
        self.palette_combo.setToolTip("Выберите одну из 10 цветовых палитр KRAI PLAYER")
        for label, key in PALETTE_OPTIONS:
            self.palette_combo.addItem(label, key)
        saved_palette = self.db.get_setting("ui_palette", "silver")
        palette_index = self.palette_combo.findData(saved_palette)
        self.palette_combo.setCurrentIndex(max(0, palette_index))
        self.palette_combo.currentIndexChanged.connect(self.apply_ui_scale)
        palette_row.addWidget(self.palette_combo)
        palette_row.addStretch()
        pl.addLayout(palette_row)

        gradient_row = QHBoxLayout()
        gradient_row.addWidget(QLabel("Стиль градиента:"))
        self.gradient_combo = QComboBox()
        self.gradient_combo.setToolTip("Изменяет направление градиентов интерфейса")
        for label, key in GRADIENT_OPTIONS:
            self.gradient_combo.addItem(label, key)
        saved_gradient = self.db.get_setting("ui_gradient", "diagonal")
        gradient_index = self.gradient_combo.findData(saved_gradient)
        self.gradient_combo.setCurrentIndex(max(0, gradient_index))
        self.gradient_combo.currentIndexChanged.connect(self.apply_ui_scale)
        gradient_row.addWidget(self.gradient_combo)
        gradient_row.addStretch()
        pl.addLayout(gradient_row)

        sc_row = QHBoxLayout()
        sc_row.addWidget(QLabel("Масштабирование интерфейса:"))
        self.scale_combo = QComboBox()
        self.scale_combo.setToolTip("Масштаб интерфейса от 10% до 130%")
        for percent in range(10, 131, 5):
            self.scale_combo.addItem(f"{percent}%", f"{percent / 100:.2f}")
        saved_scale = self.db.get_setting("ui_scale", "1.00")
        idx = self.scale_combo.findData(saved_scale)
        if idx < 0:
            idx = self.scale_combo.findData("1.00")
        self.scale_combo.setCurrentIndex(max(0, idx))
        self.scale_combo.currentIndexChanged.connect(self.apply_ui_scale)
        sc_row.addWidget(self.scale_combo)
        sc_row.addStretch()
        pl.addLayout(sc_row)

        # The current application has one compact/mini transport-only mode.
        opacity_row = QHBoxLayout()
        opacity_row.addWidget(QLabel("Прозрачность мини/компактного режима:"))
        self.mini_opacity_slider = QSlider(Qt.Horizontal)
        self.mini_opacity_slider.setRange(10, 100)
        self.mini_opacity_slider.setSingleStep(2)
        self.mini_opacity_slider.setPageStep(2)
        self.mini_opacity_slider.setMinimumWidth(100)
        self.mini_opacity_slider.setMaximumWidth(220)
        self.mini_opacity_slider.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        try:
            saved_mini_opacity = int(self.db.get_setting("mini_window_opacity", "100"))
        except (TypeError, ValueError):
            saved_mini_opacity = 100
        saved_mini_opacity = _normalize_opacity_percent(saved_mini_opacity)
        self.mini_opacity_slider.setValue(saved_mini_opacity)
        self.mini_opacity_lbl = QLabel(f"{saved_mini_opacity}%")
        self.mini_opacity_slider.valueChanged.connect(self.on_mini_opacity_changed)
        opacity_row.addWidget(self.mini_opacity_slider)
        opacity_row.addWidget(self.mini_opacity_lbl)
        opacity_row.addStretch()
        pl.addLayout(opacity_row)

        opacity_hint = QLabel(
            "Прозрачность применяется плавно при изменении ползунка и сохраняется после перезапуска."
        )
        opacity_hint.setStyleSheet("color: #AEBBC6; font-size: 11px;")
        pl.addWidget(opacity_hint)

        hotkey_title = QLabel("Настраиваемые горячие клавиши")
        hotkey_title.setStyleSheet("font-weight: 800; color: #E8EEF3; font-size: 13px;")
        pl.addWidget(hotkey_title)
        hotkey_grid = QGridLayout()
        self.hotkey_editors = {}
        for index, (action, default_sequence) in enumerate(DEFAULT_CONFIGURABLE_SHORTCUTS.items()):
            row = index // 2
            column = (index % 2) * 2
            label = QLabel(CONFIGURABLE_SHORTCUT_LABELS[action] + ":")
            editor = QKeySequenceEdit(self)
            saved_sequence = self.db.get_setting(f"hotkey_{action}", default_sequence)
            editor.setKeySequence(QKeySequence(saved_sequence))
            editor.setMaximumSequenceLength(1)
            editor.setMaximumWidth(150)
            hotkey_grid.addWidget(label, row, column)
            hotkey_grid.addWidget(editor, row, column + 1)
            self.hotkey_editors[action] = editor
        pl.addLayout(hotkey_grid)

        hotkey_actions = QHBoxLayout()
        self.hotkey_save_btn = QPushButton("Сохранить сочетания")
        self.hotkey_save_btn.setProperty("class", "NeonPrimary")
        self.hotkey_save_btn.clicked.connect(self.save_configurable_shortcuts)
        hotkey_actions.addWidget(self.hotkey_save_btn)
        self.hotkey_reset_btn = QPushButton("По умолчанию")
        self.hotkey_reset_btn.setProperty("class", "NeonSecondary")
        self.hotkey_reset_btn.clicked.connect(self.reset_configurable_shortcuts)
        hotkey_actions.addWidget(self.hotkey_reset_btn)
        self.hotkey_status_lbl = QLabel("Нажмите поле и введите одно сочетание клавиш.")
        self.hotkey_status_lbl.setStyleSheet("color: #AEBBC6; font-size: 10px;")
        hotkey_actions.addWidget(self.hotkey_status_lbl, 1)
        pl.addLayout(hotkey_actions)

        self.folders_list = QListWidget()
        pl.addWidget(self.folders_list, 1)

        developer_row = QHBoxLayout()
        developer_caption = QLabel("РАЗРАБОТЧИК")
        developer_caption.setStyleSheet(
            "color: #AEBBC6; font-size: 10px; font-weight: 800; letter-spacing: 1px;"
        )
        developer_name = QLabel("Иван Комиксов")
        developer_name.setStyleSheet(
            "color: #F1F5F8; font-size: 14px; font-weight: 800;"
        )
        developer_row.addWidget(developer_caption)
        developer_row.addStretch()
        developer_row.addWidget(developer_name)
        pl.addLayout(developer_row)

        lay.addWidget(panel)
        page.setWidget(content)
        return page

    def _build_transport_bar(self, parent_layout: QVBoxLayout):
        self.transport_bar = QFrame()
        self.transport_bar.setObjectName("TransportBar")
        self.transport_bar.setMinimumHeight(96)
        self.transport_bar.setMaximumHeight(124)
        tl = QVBoxLayout(self.transport_bar)
        tl.setContentsMargins(20, 8, 20, 8)
        tl.setSpacing(4)

        # The transport header and seek bar occupy separate rows. This prevents
        # title/volume controls from squeezing the time labels and seek slider
        # in normal window mode at compact widths or elevated Windows DPI.
        transport_header = QHBoxLayout()
        transport_header.setSpacing(12)

        info = QVBoxLayout()
        self.now_title_lbl = QLabel("KRAI PLAYER готов")
        self.now_title_lbl.setProperty("fullText", "KRAI PLAYER готов")
        self.now_title_lbl.setStyleSheet("font-weight: 800; color: #FFFFFF;")
        self.now_title_lbl.setMinimumWidth(0)
        self.now_title_lbl.setMaximumWidth(250)
        self.now_title_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.now_sub_lbl = QLabel("Выберите файл")
        self.now_sub_lbl.setProperty("fullText", "Выберите файл")
        self.now_sub_lbl.setStyleSheet("color: #AEBBC6;")
        self.now_sub_lbl.setMinimumWidth(0)
        self.now_sub_lbl.setMaximumWidth(250)
        self.now_sub_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        info.addWidget(self.now_title_lbl)
        info.addWidget(self.now_sub_lbl)
        transport_header.addLayout(info, 1)

        mid = QVBoxLayout()
        btns = QHBoxLayout()
        btns.addStretch()
        self.shuffle_btn = PremiumIconButton("shuffle")
        self.shuffle_btn.setProperty("class", "TransportBtn")
        self.shuffle_btn.setCheckable(True)
        self.shuffle_btn.setChecked(self.shuffle_enabled)
        self.shuffle_btn.clicked.connect(self.toggle_shuffle)
        btns.addWidget(self.shuffle_btn)

        prev_btn = PremiumIconButton("previous")
        prev_btn.setProperty("class", "TransportBtn")
        prev_btn.clicked.connect(self.play_previous)
        btns.addWidget(prev_btn)

        self.play_pause_btn = PremiumIconButton("play")
        self.play_pause_btn.setProperty("class", "PlayHeroBtn")
        self.play_pause_btn.clicked.connect(self.engine.toggle_play_pause)
        btns.addWidget(self.play_pause_btn)

        next_btn = PremiumIconButton("next")
        next_btn.setProperty("class", "TransportBtn")
        next_btn.clicked.connect(self.play_next)
        btns.addWidget(next_btn)

        self.repeat_btn = PremiumIconButton("repeat")
        self.repeat_btn.setProperty("class", "TransportBtn")
        self.repeat_btn.setFixedSize(48, 46)
        self.repeat_btn.setCheckable(True)
        self.repeat_btn.setToolTip("Режим повтора: " + self.repeat_mode)
        self.repeat_btn.clicked.connect(self.cycle_repeat_mode)
        btns.addWidget(self.repeat_btn)
        btns.addStretch()
        mid.addLayout(btns)
        transport_header.addLayout(mid, 2)

        vol = QHBoxLayout()
        self.mute_btn = PremiumIconButton("volume")
        self.mute_btn.setProperty("class", "TransportBtn")
        self.mute_btn.clicked.connect(self.toggle_mute)
        vol.addWidget(self.mute_btn)

        self.vol_slider = StableVolumeSlider(Qt.Horizontal)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setSingleStep(2)
        self.vol_slider.setPageStep(2)
        self.vol_slider.setMinimumWidth(64)
        self.vol_slider.setMaximumWidth(110)
        self.vol_slider.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        _style_chrome_volume_slider(self.vol_slider)
        self.vol_slider.valueChanged.connect(self.on_volume_changed)
        vol.addWidget(self.vol_slider)

        self.vol_lbl = QLabel(f"{DEFAULT_VOLUME}%")
        self.vol_lbl.setMinimumWidth(36)
        vol.addWidget(self.vol_lbl)

        self.mini_mode_btn = PremiumIconButton("mini")
        self.mini_mode_btn.setProperty("class", "TransportBtn")
        self.mini_mode_btn.setFixedSize(44, 44)
        self.mini_mode_btn.setToolTip("Переключить компактный режим")
        self.mini_mode_btn.clicked.connect(self.toggle_mini_mode)
        vol.addWidget(self.mini_mode_btn)
        transport_header.addLayout(vol)

        seek = QHBoxLayout()
        seek.setSpacing(8)
        self.cur_time_lbl = ClickableLabel("00:00")
        self.cur_time_lbl.setCursor(Qt.PointingHandCursor)
        self.cur_time_lbl.setMinimumWidth(68)
        self.cur_time_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.cur_time_lbl.setToolTip("Нажмите, чтобы переключить прошедшее/оставшееся время")
        self.cur_time_lbl.clicked.connect(self.toggle_time_display_mode)
        self.seek_slider = QSlider(Qt.Horizontal)
        self.seek_slider.setRange(0, 1000)
        self.seek_slider.setMinimumWidth(100)
        self.seek_slider.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.seek_slider.sliderPressed.connect(lambda: setattr(self, "_is_seeking", True))
        self.seek_slider.sliderReleased.connect(self.on_seek_released)
        self.tot_time_lbl = QLabel("00:00")
        self.tot_time_lbl.setMinimumWidth(68)
        self.tot_time_lbl.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        seek.addWidget(self.cur_time_lbl)
        seek.addWidget(self.seek_slider, 1)
        seek.addWidget(self.tot_time_lbl)
        tl.addLayout(transport_header)
        tl.addLayout(seek)
        parent_layout.addWidget(self.transport_bar)

    def toggle_mini_mode(self):
        """Switch between the full player and a Winamp-like button-only compact window."""
        if not self._mini_mode:
            self._normal_window_size = QSize(self.size())
            self._normal_minimum_size = QSize(self.minimumSize())
            self._mini_mode = True
            opacity = _normalize_opacity_percent(
                self.db.get_setting("mini_window_opacity", "100")
            )
            self.setWindowOpacity(opacity / 100.0)

            self.main_content.hide()
            # Video pages hide the regular transport strip; compact mode must
            # explicitly expose it or the mini window becomes completely blank.
            self.transport_bar.show()
            # Keep the current title, playback clock, seek and master-volume
            # control available in Mini Player. Only secondary metadata and
            # shuffle/repeat actions are collapsed to preserve the compact UI.
            self.now_sub_lbl.hide()
            self.shuffle_btn.hide()
            self.repeat_btn.hide()

            self.transport_bar.setFixedHeight(112)
            self.transport_bar.layout().setContentsMargins(12, 6, 12, 6)
            self.mini_mode_btn.set_icon_name("restore")
            self.mini_mode_btn.setToolTip("Вернуть полный режим")
            self.setMinimumSize(600, 136)
            self.setMaximumSize(16777215, 16777215)
            self.resize(720, 142)
            self.setWindowTitle("KRAI PLAYER — Mini")
            self.mini_mode_btn.setFocus(Qt.OtherFocusReason)
            return

        self._mini_mode = False
        self.setWindowOpacity(1.0)
        self.main_content.show()
        for widget in (
            self.now_title_lbl,
            self.now_sub_lbl,
            self.cur_time_lbl,
            self.seek_slider,
            self.tot_time_lbl,
            self.vol_slider,
            self.vol_lbl,
            self.shuffle_btn,
            self.repeat_btn,
        ):
            widget.show()

        self.transport_bar.setMinimumHeight(96)
        self.transport_bar.setMaximumHeight(124)
        self.transport_bar.layout().setContentsMargins(20, 8, 20, 8)
        self.transport_bar.setVisible(getattr(self, "_current_page_key", "music") != "video")
        self.mini_mode_btn.set_icon_name("mini")
        self.mini_mode_btn.setToolTip("Компактный режим Winamp")
        self.setMinimumSize(
            self._normal_minimum_size or QSize(0, 0)
        )
        self.setWindowTitle("KRAI PLAYER — Premium Silver")
        if self._normal_window_size and self._normal_window_size.isValid():
            self.resize(self._normal_window_size)
        else:
            self.resize(1380, 860)
        self._normal_window_size = None
        self._normal_minimum_size = None
        self.raise_()
        self.activateWindow()

    def _create_visualizer_style_selector(self, large=False):
        button = QPushButton("ОФОРМЛЕНИЕ  ▾")
        button.setCursor(Qt.PointingHandCursor)
        button.setFixedHeight(36 if large else 30)
        button.setMinimumWidth(178 if large else 150)
        button.setStyleSheet("""
            QPushButton {
                color: #EAF1F6;
                background: qlineargradient(x1:0,y1:0,x2:0,y2:1,
                    stop:0 rgba(150,166,180,.72), stop:.45 rgba(64,78,91,.88),
                    stop:1 rgba(25,34,43,.94));
                border: 1px solid rgba(235,244,250,.34);
                border-top: 1px solid rgba(255,255,255,.62);
                border-radius: 10px;
                padding: 5px 13px;
                font-size: 10px;
                font-weight: 850;
                letter-spacing: .5px;
                text-align: left;
            }
            QPushButton:hover { border-color: #F4F8FB; color: #FFFFFF; }
            QPushButton:pressed { background: #26323D; }
        """)
        menu = QMenu(button)
        menu.setStyleSheet("""
            QMenu { background: #202A34; color: #EEF3F7; border: 1px solid rgba(225,237,246,.34); border-radius: 11px; padding: 7px; }
            QMenu::item { padding: 9px 28px 9px 13px; border-radius: 7px; min-width: 190px; }
            QMenu::item:selected { background: rgba(170,190,207,.28); color: #FFFFFF; }
            QMenu::item:checked { color: #FFFFFF; background: rgba(183,202,218,.20); }
        """)
        actions = {}
        choices = (
            ("metal", "✦  Premium Spectrum"),
            ("neon", "〰  Neon Wave"),
            ("classic", "▥  Classic Equalizer"),
            ("glass", "▤  Glass Spectrum"),
            ("waves", "≈  Liquid Waves"),
            ("circular", "◉  Circular"),
            ("particles", "✧  Particles"),
            ("pulse", "●  Bass Pulse"),
            ("minimal", "／  Minimal"),
            ("fire", "✦  Fire / Flame"),
        )
        for style_name, label in choices:
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setData(style_name)
            actions[style_name] = action
        menu.triggered.connect(
            lambda action: self.set_visualizer_style(str(action.data()))
        )
        button.setMenu(menu)
        button._style_actions = actions
        self._sync_visualizer_style_buttons()
        return button

    def set_visualizer_style(self, style_name):
        self.visualizer.set_style(style_name)
        self.db.set_setting("visualizer_style", style_name)
        self._sync_visualizer_style_buttons()

    def set_visualizer_height(self, height):
        """Apply and persist the music-page visualizer height."""
        height = max(116, min(280, int(height)))
        if getattr(self, "visualizer_size_value", None):
            self.visualizer_size_value.setText(f"{height}px")
        if getattr(self, "visualizer", None) and not getattr(self, "_visualizer_fullscreen", False):
            self.visualizer.setFixedHeight(height)
            host = getattr(self, "_visualizer_host", None)
            if host is not None:
                host.setFixedHeight(height)
        if hasattr(self, "db"):
            self.db.set_setting("visualizer_height", str(height))

    def _sync_visualizer_style_buttons(self):
        selected = self.visualizer.style_name
        label = self.visualizer.STYLE_LABELS.get(selected, "PREMIUM SPECTRUM")
        for selector_name in ("_visualizer_style_selector", "_visualizer_fullscreen_style_selector"):
            selector = getattr(self, selector_name, None)
            if selector:
                selector.setText(f"{label}  ▾")
                for name, action in getattr(selector, "_style_actions", {}).items():
                    action.setChecked(name == selected)

    def _build_visualizer_fullscreen_controls(self, parent):
        panel = QFrame(parent)
        panel.setObjectName("VisualizerFullscreenControls")
        panel.setStyleSheet("""
            QFrame#VisualizerFullscreenControls {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 rgba(62, 74, 86, 232), stop:0.12 rgba(28, 37, 46, 238),
                    stop:1 rgba(10, 15, 21, 244));
                border-top: 1px solid rgba(235, 243, 249, 0.42);
            }
            QFrame#VisualizerFullscreenControls QLabel {
                color: #E8EEF3;
                background: transparent;
                border: none;
            }
            QFrame#VisualizerFullscreenControls QSlider::groove:horizontal {
                height: 5px;
                background: rgba(160, 174, 186, 0.34);
                border-radius: 2px;
            }
            QFrame#VisualizerFullscreenControls QSlider::sub-page:horizontal {
                background: #D7E0E7;
                border-radius: 2px;
            }
            QFrame#VisualizerFullscreenControls QSlider::handle:horizontal {
                width: 13px;
                margin: -5px 0;
                border-radius: 6px;
                background: #F4F7F9;
                border: 1px solid #9EABB5;
            }
        """)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(26, 9, 26, 10)
        layout.setSpacing(7)

        header = QHBoxLayout()
        title = QLabel("KRAI  /  VISUAL EXPERIENCE")
        title.setStyleSheet("font-size: 11px; font-weight: 900; letter-spacing: 1.6px; color: #F7FAFC;")
        header.addWidget(title, 1)
        hint = QLabel("DOUBLE CLICK / ESC — ВЫХОД")
        hint.setStyleSheet("font-size: 9px; font-weight: 700; color: #AEBBC6;")
        header.addWidget(hint)

        self.visualizer_fullscreen_mini_btn = PremiumIconButton("mini")
        self.visualizer_fullscreen_mini_btn.setProperty("class", "TransportBtn")
        self.visualizer_fullscreen_mini_btn.setFixedSize(44, 44)
        self.visualizer_fullscreen_mini_btn.setToolTip("Перейти в компактный режим")
        self.visualizer_fullscreen_mini_btn.clicked.connect(self._visualizer_fullscreen_to_mini)
        header.addWidget(self.visualizer_fullscreen_mini_btn)

        self.visualizer_fullscreen_exit_btn = PremiumIconButton("fullscreen-exit")
        self.visualizer_fullscreen_exit_btn.setProperty("class", "TransportBtn")
        self.visualizer_fullscreen_exit_btn.setFixedSize(44, 44)
        self.visualizer_fullscreen_exit_btn.setToolTip("Выйти из полноэкранного режима")
        self.visualizer_fullscreen_exit_btn.clicked.connect(self.exit_visualizer_fullscreen)
        header.addWidget(self.visualizer_fullscreen_exit_btn)
        layout.addLayout(header)

        modes = QHBoxLayout()
        modes.addStretch()
        self._visualizer_fullscreen_style_selector = self._create_visualizer_style_selector(large=True)
        modes.addWidget(self._visualizer_fullscreen_style_selector)
        modes.addStretch()
        layout.addLayout(modes)

        seek_row = QHBoxLayout()
        seek_row.setSpacing(8)
        self.visualizer_fullscreen_cur_time_lbl = ClickableLabel("00:00")
        self.visualizer_fullscreen_cur_time_lbl.setCursor(Qt.PointingHandCursor)
        self.visualizer_fullscreen_cur_time_lbl.setMinimumWidth(68)
        self.visualizer_fullscreen_cur_time_lbl.setAlignment(
            Qt.AlignRight | Qt.AlignVCenter
        )
        self.visualizer_fullscreen_cur_time_lbl.setToolTip(
            "Нажмите, чтобы переключить прошедшее/оставшееся время"
        )
        self.visualizer_fullscreen_cur_time_lbl.clicked.connect(
            self.toggle_time_display_mode
        )
        self.visualizer_fullscreen_seek_slider = QSlider(Qt.Horizontal)
        self.visualizer_fullscreen_seek_slider.setRange(0, 1000)
        self.visualizer_fullscreen_seek_slider.setMinimumWidth(160)
        self.visualizer_fullscreen_seek_slider.setSizePolicy(
            QSizePolicy.Expanding, QSizePolicy.Fixed
        )
        self.visualizer_fullscreen_seek_slider.sliderPressed.connect(
            lambda: setattr(self, "_is_seeking", True)
        )
        self.visualizer_fullscreen_seek_slider.sliderMoved.connect(
            self.on_visualizer_fullscreen_seek_moved
        )
        self.visualizer_fullscreen_seek_slider.sliderReleased.connect(
            self.on_visualizer_fullscreen_seek_released
        )
        self.visualizer_fullscreen_tot_time_lbl = QLabel("—:—")
        self.visualizer_fullscreen_tot_time_lbl.setMinimumWidth(68)
        self.visualizer_fullscreen_tot_time_lbl.setAlignment(
            Qt.AlignLeft | Qt.AlignVCenter
        )
        seek_row.addWidget(self.visualizer_fullscreen_cur_time_lbl)
        seek_row.addWidget(self.visualizer_fullscreen_seek_slider, 1)
        seek_row.addWidget(self.visualizer_fullscreen_tot_time_lbl)
        layout.addLayout(seek_row)

        transport = QHBoxLayout()
        transport.setSpacing(10)
        transport.addStretch()

        self.visualizer_fullscreen_previous_btn = PremiumIconButton("previous")
        self.visualizer_fullscreen_previous_btn.setProperty("class", "TransportBtn")
        self.visualizer_fullscreen_previous_btn.setFixedSize(50, 50)
        self.visualizer_fullscreen_previous_btn.setToolTip("Предыдущий трек")
        self.visualizer_fullscreen_previous_btn.clicked.connect(self.play_previous)
        transport.addWidget(self.visualizer_fullscreen_previous_btn)

        self.visualizer_fullscreen_play_pause_btn = PremiumIconButton(self.play_pause_btn.icon_name)
        self.visualizer_fullscreen_play_pause_btn.setProperty("class", "PlayHeroBtn")
        self.visualizer_fullscreen_play_pause_btn.setFixedSize(60, 60)
        self.visualizer_fullscreen_play_pause_btn.setToolTip("Пауза / Продолжить")
        self.visualizer_fullscreen_play_pause_btn.clicked.connect(self.engine.toggle_play_pause)
        transport.addWidget(self.visualizer_fullscreen_play_pause_btn)

        self.visualizer_fullscreen_next_btn = PremiumIconButton("next")
        self.visualizer_fullscreen_next_btn.setProperty("class", "TransportBtn")
        self.visualizer_fullscreen_next_btn.setFixedSize(50, 50)
        self.visualizer_fullscreen_next_btn.setToolTip("Следующий трек")
        self.visualizer_fullscreen_next_btn.clicked.connect(self.play_next)
        transport.addWidget(self.visualizer_fullscreen_next_btn)

        self.visualizer_fullscreen_repeat_btn = PremiumIconButton(self.repeat_btn.icon_name)
        self.visualizer_fullscreen_repeat_btn.setProperty("class", "TransportBtn")
        self.visualizer_fullscreen_repeat_btn.setFixedSize(50, 50)
        self.visualizer_fullscreen_repeat_btn.setCheckable(True)
        self.visualizer_fullscreen_repeat_btn.setChecked(self.repeat_mode != "off")
        self.visualizer_fullscreen_repeat_btn.setToolTip(self.repeat_btn.toolTip())
        self.visualizer_fullscreen_repeat_btn.clicked.connect(self.cycle_repeat_mode)
        transport.addWidget(self.visualizer_fullscreen_repeat_btn)

        transport.addStretch()

        self.visualizer_fullscreen_mute_btn = PremiumIconButton(self.mute_btn.icon_name)
        self.visualizer_fullscreen_mute_btn.setProperty("class", "TransportBtn")
        self.visualizer_fullscreen_mute_btn.setFixedSize(50, 50)
        self.visualizer_fullscreen_mute_btn.setToolTip("Включить / выключить звук")
        self.visualizer_fullscreen_mute_btn.clicked.connect(self.toggle_mute)
        transport.addWidget(self.visualizer_fullscreen_mute_btn)

        self.visualizer_fullscreen_vol_slider = StableVolumeSlider(Qt.Horizontal)
        self.visualizer_fullscreen_vol_slider.setRange(0, 100)
        self.visualizer_fullscreen_vol_slider.setSingleStep(2)
        self.visualizer_fullscreen_vol_slider.setPageStep(2)
        self.visualizer_fullscreen_vol_slider.setFixedWidth(150)
        _style_chrome_volume_slider(self.visualizer_fullscreen_vol_slider)
        self.visualizer_fullscreen_vol_slider.valueChanged.connect(self.on_volume_changed)
        transport.addWidget(self.visualizer_fullscreen_vol_slider)

        self.visualizer_fullscreen_vol_lbl = QLabel(f"{self.vol_slider.value()}%")
        self.visualizer_fullscreen_vol_lbl.setMinimumWidth(38)
        transport.addWidget(self.visualizer_fullscreen_vol_lbl)
        layout.addLayout(transport)

        self.visualizer_fullscreen_vol_slider.blockSignals(True)
        self.visualizer_fullscreen_vol_slider.setValue(self.vol_slider.value())
        self.visualizer_fullscreen_vol_slider.blockSignals(False)
        position_ms = self.engine.get_position_ms()
        duration_ms = self.engine.get_duration_ms()
        self.visualizer_fullscreen_cur_time_lbl.setText(
            format_track_position(position_ms, duration_ms, self._show_remaining_time)
        )
        self.visualizer_fullscreen_tot_time_lbl.setText(
            format_ms(duration_ms) if duration_ms > 0 else "—:—"
        )
        self.visualizer_fullscreen_seek_slider.setEnabled(duration_ms > 0)
        if duration_ms > 0:
            self.visualizer_fullscreen_seek_slider.setValue(
                max(0, min(1000, int(position_ms * 1000 / duration_ms)))
            )
        self._sync_visualizer_style_buttons()
        return panel

    def _build_fullscreen_controls(self, parent):
        """Create a separate transport panel shown only when the cursor approaches the bottom."""
        panel = QFrame(parent)
        panel.setObjectName("FullscreenControls")
        panel.setStyleSheet("""
            QFrame#FullscreenControls {
                background-color: rgba(15, 21, 27, 238);
                border-top: 1px solid rgba(220, 232, 241, 0.42);
            }
            QFrame#FullscreenControls QLabel {
                color: #E8EEF3;
                background: transparent;
                border: none;
            }
            QFrame#FullscreenControls QLabel#FullscreenMediaTitle {
                color: #F7FAFC;
                font-size: 13px;
                font-weight: 700;
            }
            /* Transport buttons inherit the shared metallic TransportBtn / PlayHeroBtn theme. */
            QFrame#FullscreenControls QSlider::groove:horizontal {
                height: 5px;
                background: rgba(160, 174, 186, 0.34);
                border-radius: 2px;
            }
            QFrame#FullscreenControls QSlider::sub-page:horizontal {
                background: #D7E0E7;
                border-radius: 2px;
            }
            QFrame#FullscreenControls QSlider::handle:horizontal {
                width: 13px;
                margin: -5px 0;
                border-radius: 6px;
                background: #F4F7F9;
                border: 1px solid #9EABB5;
            }
        """)

        layout = QVBoxLayout(panel)
        layout.setContentsMargins(26, 10, 26, 9)
        layout.setSpacing(6)

        header = QHBoxLayout()
        self.fullscreen_title_lbl = QLabel("KRAI PLAYER")
        self.fullscreen_title_lbl.setObjectName("FullscreenMediaTitle")
        header.addWidget(self.fullscreen_title_lbl, 1)

        more_btn = PremiumIconButton("more")
        more_btn.setProperty("class", "TransportBtn")
        more_btn.setFixedSize(44, 44)
        more_btn.setToolTip("Настройки видео, аудиодорожки и субтитры")
        more_btn.clicked.connect(lambda: self.show_video_context_menu(QCursor.pos()))
        header.addWidget(more_btn)

        mini_btn = PremiumIconButton("mini")
        mini_btn.setProperty("class", "TransportBtn")
        mini_btn.setFixedSize(44, 44)
        mini_btn.setToolTip("Перейти в компактный режим")
        mini_btn.clicked.connect(self._video_fullscreen_to_mini)
        header.addWidget(mini_btn)

        exit_btn = PremiumIconButton("fullscreen-exit")
        exit_btn.setProperty("class", "TransportBtn")
        exit_btn.setFixedSize(44, 44)
        exit_btn.setToolTip("Выйти из полноэкранного режима (Esc)")
        exit_btn.clicked.connect(self.exit_fullscreen)
        header.addWidget(exit_btn)
        layout.addLayout(header)

        seek_row = QHBoxLayout()
        self.fullscreen_cur_time_lbl = ClickableLabel("00:00")
        self.fullscreen_cur_time_lbl.setCursor(Qt.PointingHandCursor)
        self.fullscreen_cur_time_lbl.setToolTip(
            "Нажмите, чтобы переключить прошедшее/оставшееся время"
        )
        self.fullscreen_cur_time_lbl.clicked.connect(self.toggle_time_display_mode)
        self.fullscreen_seek_slider = QSlider(Qt.Horizontal)
        self.fullscreen_seek_slider.setRange(0, 1000)
        self.fullscreen_seek_slider.setMinimumWidth(240)
        self.fullscreen_seek_slider.sliderPressed.connect(
            lambda: setattr(self, "_is_seeking", True)
        )
        self.fullscreen_seek_slider.sliderReleased.connect(self.on_fullscreen_seek_released)
        self.fullscreen_tot_time_lbl = QLabel("—:—")
        seek_row.addWidget(self.fullscreen_cur_time_lbl)
        seek_row.addWidget(self.fullscreen_seek_slider, 1)
        seek_row.addWidget(self.fullscreen_tot_time_lbl)
        layout.addLayout(seek_row)

        transport = QHBoxLayout()
        transport.addStretch()

        previous_btn = PremiumIconButton("previous")
        previous_btn.setProperty("class", "TransportBtn")
        previous_btn.setToolTip("Предыдущий файл")
        previous_btn.clicked.connect(self.play_previous)
        transport.addWidget(previous_btn)

        self.fullscreen_play_pause_btn = PremiumIconButton("play")
        self.fullscreen_play_pause_btn.setProperty("class", "PlayHeroBtn")
        self.fullscreen_play_pause_btn.setToolTip("Пауза / Продолжить")
        self.fullscreen_play_pause_btn.clicked.connect(self.engine.toggle_play_pause)
        transport.addWidget(self.fullscreen_play_pause_btn)

        next_btn = PremiumIconButton("next")
        next_btn.setProperty("class", "TransportBtn")
        next_btn.setToolTip("Следующий файл")
        next_btn.clicked.connect(self.play_next)
        transport.addWidget(next_btn)

        self.fullscreen_repeat_btn = PremiumIconButton("repeat")
        self.fullscreen_repeat_btn.setProperty("class", "TransportBtn")
        self.fullscreen_repeat_btn.setFixedSize(48, 46)
        self.fullscreen_repeat_btn.setCheckable(True)
        self.fullscreen_repeat_btn.setToolTip("Режим повтора")
        self.fullscreen_repeat_btn.clicked.connect(self.cycle_repeat_mode)
        self._refresh_repeat_icon()
        transport.addWidget(self.fullscreen_repeat_btn)

        transport.addStretch()

        self.fullscreen_mute_btn = PremiumIconButton("volume")
        self.fullscreen_mute_btn.setProperty("class", "TransportBtn")
        self.fullscreen_mute_btn.setToolTip("Включить / выключить звук")
        self.fullscreen_mute_btn.clicked.connect(self.toggle_mute)
        transport.addWidget(self.fullscreen_mute_btn)

        self.fullscreen_vol_slider = StableVolumeSlider(Qt.Horizontal)
        self.fullscreen_vol_slider.setRange(0, 100)
        self.fullscreen_vol_slider.setSingleStep(2)
        self.fullscreen_vol_slider.setPageStep(2)
        self.fullscreen_vol_slider.setFixedWidth(126)
        _style_chrome_volume_slider(self.fullscreen_vol_slider)
        self.fullscreen_vol_slider.valueChanged.connect(self.on_volume_changed)
        transport.addWidget(self.fullscreen_vol_slider)

        self.fullscreen_vol_lbl = QLabel("80%")
        self.fullscreen_vol_lbl.setMinimumWidth(38)
        transport.addWidget(self.fullscreen_vol_lbl)
        layout.addLayout(transport)

        self.fullscreen_vol_slider.blockSignals(True)
        self.fullscreen_vol_slider.setValue(self.vol_slider.value())
        self.fullscreen_vol_slider.blockSignals(False)
        self.fullscreen_play_pause_btn.set_icon_name(self.play_pause_btn.icon_name)
        self.fullscreen_mute_btn.set_icon_name(self.mute_btn.icon_name)
        self.fullscreen_repeat_btn.set_icon_name(self.repeat_btn.icon_name)
        self.fullscreen_vol_lbl.setText(f"{self.vol_slider.value()}%")
        self.fullscreen_title_lbl.setText(self.now_title_lbl.text())

        # Build the fullscreen overlay from the current playback state, including paused playback.
        current_ms = self.engine.get_position_ms()
        duration_ms = self.engine.get_duration_ms()
        self.fullscreen_cur_time_lbl.setText(
            format_track_position(current_ms, duration_ms, self._show_remaining_time)
        )
        self.fullscreen_tot_time_lbl.setText(
            format_ms(duration_ms) if duration_ms > 0 else "—:—"
        )
        if duration_ms > 0:
            self.fullscreen_seek_slider.setValue(int((current_ms / duration_ms) * 1000))
        return panel

    def on_fullscreen_seek_released(self):
        self._is_seeking = False
        duration = self.engine.get_duration_ms()
        if duration > 0:
            self.engine.seek_ms(
                int((self.fullscreen_seek_slider.value() / 1000.0) * duration)
            )

    def on_visualizer_fullscreen_seek_moved(self, value: int):
        """Preview the selected position in the fullscreen visualizer transport."""
        duration = self.engine.get_duration_ms()
        if duration <= 0:
            return
        target = max(0, min(duration, int(value) * duration // 1000))
        label = getattr(self, "visualizer_fullscreen_cur_time_lbl", None)
        if label is not None:
            label.setText(
                format_track_position(target, duration, self._show_remaining_time)
            )

    def on_visualizer_fullscreen_seek_released(self):
        self._is_seeking = False
        duration = self.engine.get_duration_ms()
        slider = getattr(self, "visualizer_fullscreen_seek_slider", None)
        if duration > 0 and slider is not None:
            target = max(0, min(duration, int(slider.value()) * duration // 1000))
            self.engine.seek_ms(target)

    def _connect_signals(self):
        self.engine.state_changed.connect(self.on_engine_state_changed)
        self.engine.state_changed.connect(self._on_iptv_engine_state_changed)
        self.engine.error_occurred.connect(self._on_iptv_engine_error)
        self.engine.position_changed.connect(self.on_engine_position_changed)
        self.engine.media_loaded.connect(self.on_engine_media_loaded)
        self.engine.metadata_changed.connect(self._on_engine_metadata_changed)
        self.engine.media_ended.connect(self._handle_track_finished)
        self.engine.tracks_updated.connect(self.on_tracks_updated)
        self.engine.error_occurred.connect(self._on_engine_error)
        self.engine.crossfade_cancelled.connect(self.on_crossfade_cancelled)
        self.engine.spectrum_updated.connect(self.visualizer.update_bars)

    def _should_capture_video_space(self):
        if not self.engine.current_path:
            return False
        media_info = getattr(self.engine, "current_media_info", {}) or {}
        if media_info.get("media_type") != "video":
            return False
        if self._is_fullscreen:
            window = getattr(self, "_fullscreen_window", None)
            return bool(
                (window and window.isVisible())
                or (not window and self.isFullScreen())
            )
        if not getattr(self, "pages", None) or self.pages.currentIndex() != 0:
            return False
        focus = self.focusWidget()
        if focus and any(
            focus.inherits(class_name)
            for class_name in ("QLineEdit", "QTextEdit", "QPlainTextEdit", "QComboBox", "QSpinBox")
        ):
            return False
        return True

    def _handle_space_shortcut(self):
        focus = self.focusWidget()
        if focus and any(
            focus.inherits(class_name)
            for class_name in ("QLineEdit", "QTextEdit", "QPlainTextEdit", "QComboBox", "QSpinBox")
        ):
            return
        self.engine.toggle_play_pause()

    def _setup_shortcuts(self):
        self._configured_shortcuts = {}
        self._refresh_configurable_shortcuts()
        QShortcut(QKeySequence(Qt.Key_Right), self, activated=lambda: self.engine.seek_relative_ms(10000))
        QShortcut(QKeySequence(Qt.Key_Left), self, activated=lambda: self.engine.seek_relative_ms(-10000))
        QShortcut(QKeySequence(Qt.Key_Up), self, activated=lambda: self.handle_media_key(KEYBOARD_VOLUME_STEP))
        QShortcut(QKeySequence(Qt.Key_Down), self, activated=lambda: self.handle_media_key(-KEYBOARD_VOLUME_STEP))
        QShortcut(QKeySequence("Ctrl+M"), self, activated=self.toggle_mini_mode)
        QShortcut(QKeySequence("Ctrl+O"), self, activated=self.dialog_open_files)
        QShortcut(QKeySequence("Ctrl+Right"), self, activated=self.play_next)
        QShortcut(QKeySequence("Ctrl+Left"), self, activated=self.play_previous)
        QShortcut(QKeySequence(Qt.Key_PageDown), self, activated=self.play_next)
        QShortcut(QKeySequence(Qt.Key_PageUp), self, activated=self.play_previous)
        QShortcut(QKeySequence("F"), self, activated=self.toggle_fullscreen)
        QShortcut(QKeySequence(Qt.Key_Escape), self, activated=self.exit_fullscreen)

    def _refresh_configurable_shortcuts(self):
        """Replace the four user-editable key bindings from persisted settings."""
        for shortcut in getattr(self, "_configured_shortcuts", {}).values():
            shortcut.setEnabled(False)
            shortcut.deleteLater()
        self._configured_shortcuts = {}

        callbacks = {
            "play_pause": self._handle_space_shortcut,
            "next_track": lambda: self._handle_navigation_shortcut(True),
            "previous_track": lambda: self._handle_navigation_shortcut(False),
            "mute": self.toggle_mute,
        }
        for action, default_sequence in DEFAULT_CONFIGURABLE_SHORTCUTS.items():
            value = self.db.get_setting(f"hotkey_{action}", default_sequence)
            sequence = QKeySequence(value)
            if sequence.isEmpty():
                logger.warning("Skipping empty configured shortcut: %s", action)
                continue
            shortcut = QShortcut(sequence, self)
            shortcut.setContext(
                Qt.ApplicationShortcut if action == "play_pause" else Qt.WindowShortcut
            )
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(callbacks[action])
            self._configured_shortcuts[action] = shortcut
        self._space_shortcut = self._configured_shortcuts.get("play_pause")

    def save_configurable_shortcuts(self):
        bindings = {
            action: editor.keySequence()
            for action, editor in self.hotkey_editors.items()
        }
        valid, error = validate_shortcut_bindings(bindings)
        if not valid:
            self.hotkey_status_lbl.setText(error)
            self.hotkey_status_lbl.setStyleSheet("color: #FF9B9B; font-size: 10px;")
            return False

        for action, sequence in bindings.items():
            self.db.set_setting(f"hotkey_{action}", _shortcut_text(sequence))
        self._refresh_configurable_shortcuts()
        self.hotkey_status_lbl.setText("Сочетания сохранены.")
        self.hotkey_status_lbl.setStyleSheet("color: #B8D9C8; font-size: 10px;")
        return True

    def reset_configurable_shortcuts(self):
        for action, value in DEFAULT_CONFIGURABLE_SHORTCUTS.items():
            self.hotkey_editors[action].setKeySequence(QKeySequence(value))
        self.hotkey_status_lbl.setText("Стандартные сочетания подставлены. Нажмите «Сохранить сочетания».")
        self.hotkey_status_lbl.setStyleSheet("color: #AEBBC6; font-size: 10px;")

    def _handle_navigation_shortcut(self, forward: bool):
        """Keep N/P navigation from stealing keystrokes while a text editor is focused."""
        focused = self.focusWidget()
        if focused is not None and any(
            focused.inherits(class_name)
            for class_name in ("QLineEdit", "QTextEdit", "QPlainTextEdit")
        ):
            return
        (self.play_next if forward else self.play_previous)()

    def _on_sort_changed(self, _index: int = -1):
        """Persist the media-library sorting preference and refresh both lists."""
        sort_by = self.sort_combo.currentData() or "added_at_desc"
        self.db.set_setting("media_sort_order", str(sort_by))
        self.refresh_all_views()

    def on_crossfade_enabled_changed(self, enabled: bool):
        self.db.set_setting("crossfade_enabled", "1" if enabled else "0")
        self.crossfade_duration_slider.setEnabled(bool(enabled))
        self.crossfade_profile_combo.setEnabled(bool(enabled))
        self.crossfade_icon_btn.setChecked(bool(enabled))

    def on_crossfade_duration_changed(self, seconds: int):
        seconds = max(1, min(12, int(seconds)))
        self.crossfade_duration_lbl.setText(f"{seconds} сек.")
        self.db.set_setting("crossfade_duration", str(seconds))

    def on_crossfade_profile_changed(self, index: int):
        profile = self.crossfade_profile_combo.itemData(index) or "standard"
        self.db.set_setting("crossfade_profile", str(profile))

    def on_mini_opacity_changed(self, percent: int):
        """Keep the slider, label, persisted value and native window opacity in sync."""
        percent = _normalize_opacity_percent(percent)
        slider = getattr(self, "mini_opacity_slider", None)
        if slider is not None and slider.value() != percent:
            slider.blockSignals(True)
            slider.setValue(percent)
            slider.blockSignals(False)
        label = getattr(self, "mini_opacity_lbl", None)
        if label is not None:
            label.setText(f"{percent}%")
        self.db.set_setting("mini_window_opacity", str(percent))
        if getattr(self, "_mini_mode", False):
            self.setWindowOpacity(percent / 100.0)

    def apply_ui_scale(self, *_):
        """Apply and persist the selected interface scale."""
        try:
            scale = float(self.scale_combo.currentData() or "1.00")
        except (TypeError, ValueError):
            scale = 1.0
        scale = max(0.10, min(1.30, scale))
        self.db.set_setting("ui_scale", f"{scale:.2f}")
        palette_key = (
            self.palette_combo.currentData()
            if getattr(self, "palette_combo", None) else "silver"
        ) or "silver"
        gradient_key = (
            self.gradient_combo.currentData()
            if getattr(self, "gradient_combo", None) else "diagonal"
        ) or "diagonal"
        self.db.set_setting("ui_palette", str(palette_key))
        self.db.set_setting("ui_gradient", str(gradient_key))
        # Rebuild from the original palette template to avoid cumulative scaling.
        base_qss = build_theme_qss(str(palette_key), str(gradient_key))
        scaled_qss = re.sub(
            r"(?<![\w.])(\d+(?:\.\d+)?)px",
            lambda match: f"{float(match.group(1)) * scale:.2f}px",
            base_qss,
        )
        self.setStyleSheet(scaled_qss)

    def _init_windows_volume_sync(self):
        """Synchronize the UI/LibVLC mute with Windows master volume when available."""
        self._windows_volume = None
        self._last_windows_volume = None
        self._last_windows_muted = None
        self._windows_engine_unity_set = False
        self._volume_sync_timer = None
        try:
            self._windows_volume = WindowsMasterVolume()
        except Exception as exc:
            logger.info("Windows master volume endpoint unavailable; using LibVLC gain: %s", exc)
            self._windows_volume = None
            return

        self._volume_sync_timer = QTimer(self)
        self._volume_sync_timer.setInterval(350)
        self._volume_sync_timer.timeout.connect(self._poll_windows_volume)
        self._volume_sync_timer.start()
        self._poll_windows_volume()

    def _set_volume_widgets(self, value, *, snap=True):
        if snap:
            value = _normalize_volume_percent(value)
        else:
            try:
                value = max(0, min(100, int(value)))
            except (TypeError, ValueError):
                value = DEFAULT_VOLUME
        self._volume_percent = value
        self._volume_percent = value
        for slider_name in (
            "vol_slider", "fullscreen_vol_slider",
            "visualizer_fullscreen_vol_slider",
        ):
            slider = getattr(self, slider_name, None)
            if slider is not None and slider.value() != value:
                slider.blockSignals(True)
                try:
                    slider.setValue(value)
                finally:
                    slider.blockSignals(False)
        for label_name in (
            "vol_lbl", "fullscreen_vol_lbl",
            "visualizer_fullscreen_vol_lbl",
        ):
            label = getattr(self, label_name, None)
            if label is not None:
                label.setText(f"{value}%")

    def _apply_volume_percent(self, value, *, show_osd=False):
        """Apply one 2%-step level to Windows master volume or the LibVLC fallback."""
        value = _normalize_volume_percent(value)
        endpoint = getattr(self, "_windows_volume", None)
        if endpoint is not None:
            try:
                endpoint.refresh_endpoint()
                endpoint.set_percent(value)
                if endpoint.get_muted():
                    endpoint.set_muted(False)
                self._last_windows_volume = endpoint.get_percent()
                self._last_windows_muted = False
                # Avoid two cascaded gain stages (e.g. 50% x 50% = 25%).
                # In sync mode Windows owns the gain; LibVLC remains at unity.
                if not getattr(self, "_windows_engine_unity_set", False):
                    self.engine.set_volume(100)
                    self._windows_engine_unity_set = True
                if self.engine.is_muted():
                    self.engine.set_mute(False)
                    self._sync_mute_buttons(False)
                self._set_volume_widgets(self._last_windows_volume, snap=False)
                persisted = self._last_windows_volume
            except Exception as exc:
                logger.warning("Windows volume write failed; falling back to LibVLC gain: %s", exc)
                persisted = KraiMainWindow._fallback_to_software_volume(self, value)
        else:
            self.engine.set_volume(value)
            if value > 0 and self.engine.is_muted():
                self.engine.set_mute(False)
                self._sync_mute_buttons(False)
            self._set_volume_widgets(value)
            persisted = value

        self.db.set_setting("volume", str(persisted))
        if show_osd:
            show_osd_callback = getattr(self, "_show_fullscreen_volume_osd", None)
            if callable(show_osd_callback):
                show_osd_callback()
        return persisted

    def _fallback_to_software_volume(self, value=None):
        """Disable a failed Windows endpoint and retain a safe LibVLC software gain."""
        timer = getattr(self, "_volume_sync_timer", None)
        if timer is not None:
            timer.stop()
        endpoint = getattr(self, "_windows_volume", None)
        self._windows_volume = None
        close_endpoint = getattr(endpoint, "close", None)
        if callable(close_endpoint):
            try:
                close_endpoint()
            except Exception:
                logger.exception("Could not release the Windows master-volume endpoint")
        self._last_windows_volume = None
        self._last_windows_muted = None
        self._windows_engine_unity_set = False
        if value is None:
            try:
                value = self.db.get_setting("volume", str(DEFAULT_VOLUME))
            except Exception:
                value = DEFAULT_VOLUME
        # Preserve a previously saved odd integer during fallback. User changes
        # still move on the 2% grid; this avoids unexpectedly changing old settings.
        try:
            value = max(0, min(100, int(float(value))))
        except (TypeError, ValueError):
            value = DEFAULT_VOLUME
        self.engine.set_volume(value)
        self._set_volume_widgets(value, snap=False)
        self.db.set_setting("volume", str(value))
        return value

    def _poll_windows_volume(self):
        """Mirror changes made through Windows settings/media keys into LibVLC UI."""
        endpoint = getattr(self, "_windows_volume", None)
        if endpoint is None:
            return None
        try:
            endpoint.refresh_endpoint()
            value = max(0, min(100, int(endpoint.get_percent())))
            muted = bool(endpoint.get_muted())
        except Exception as exc:
            logger.warning("Windows volume poll failed; using persisted LibVLC volume: %s", exc)
            return KraiMainWindow._fallback_to_software_volume(self)

        if value != getattr(self, "_last_windows_volume", None):
            self._last_windows_volume = value
            self._set_volume_widgets(value, snap=False)
            try:
                self.db.set_setting("volume", str(value))
            except Exception:
                logger.exception("Could not persist Windows master volume")
        if muted != getattr(self, "_last_windows_muted", None):
            self._last_windows_muted = muted
            self.engine.set_mute(muted)
            self._sync_mute_buttons(muted)
        # When Windows owns output gain, keep the application mixer at unity.
        if not getattr(self, "_windows_engine_unity_set", False):
            self.engine.set_volume(100)
            self._windows_engine_unity_set = True
        return value

    def _restore_saved_settings(self):
        saved_scale = self.db.get_setting("ui_scale", "1.00")
        scale_index = self.scale_combo.findData(saved_scale)
        if scale_index >= 0:
            self.scale_combo.setCurrentIndex(scale_index)
        self.apply_ui_scale()
        endpoint = getattr(self, "_windows_volume", None)
        if endpoint is not None:
            try:
                endpoint.refresh_endpoint()
                vol = max(0, min(100, int(endpoint.get_percent())))
                muted = bool(endpoint.get_muted())
                self._last_windows_volume = vol
                self._last_windows_muted = muted
                self._set_volume_widgets(vol, snap=False)
                self.engine.set_volume(100)
                self._windows_engine_unity_set = True
                self.engine.set_mute(muted)
                self._sync_mute_buttons(muted)
                self.db.set_setting("volume", str(vol))
            except Exception:
                KraiMainWindow._fallback_to_software_volume(self)
        else:
            try:
                stored_volume = self.db.get_setting("volume", str(DEFAULT_VOLUME))
            except Exception:
                stored_volume = DEFAULT_VOLUME
            vol = _normalize_volume_percent(stored_volume)
            self._set_volume_widgets(vol)
            self.engine.set_volume(vol)
            self.db.set_setting("volume", str(vol))
            self._sync_mute_buttons(self.engine.is_muted())
        bands = json.loads(self.db.get_setting("eq_bands", "[0,0,0,0,0,0,0,0,0,0]"))
        preamp = max(-20.0, min(20.0, float(self.db.get_setting("eq_preamp", "0.0"))))
        saved_preset = self.db.get_setting("eq_preset", "Flat")
        self._refresh_eq_preset_combo(saved_preset)
        self.eq_preamp_slider.blockSignals(True)
        self.eq_preamp_slider.setValue(int(preamp * 10))
        self.eq_preamp_slider.blockSignals(False)
        self.eq_preamp_value_label.setText(f"{preamp:+.1f} dB")
        for i, b in enumerate(bands[:10]):
            self.eq_sliders[i].blockSignals(True)
            self.eq_sliders[i].setValue(int(b * 10))
            self.eq_sliders[i].blockSignals(False)
        self.engine.set_equalizer(preamp, bands)

    def _capture_tab_playback_state(self, tab: str):
        """Keep a page's active media, exact position and queue before switching away."""
        if tab not in ("video", "music"):
            return
        media_info = getattr(self.engine, "current_media_info", {}) or {}
        expected_type = "audio" if tab == "music" else "video"
        path = getattr(self.engine, "current_path", "")
        if not path or media_info.get("media_type") != expected_type:
            return

        previous = self._tab_playback_state.get(tab)
        same_suspended_item = (
            previous
            and os.path.normcase(os.path.abspath(previous.get("file_path", "")))
            == os.path.normcase(os.path.abspath(path))
            and not self.engine.is_playing()
        )
        if same_suspended_item:
            return

        if not media_info.get("is_online"):
            self.save_current_progress()
        was_playing = self.engine.is_playing()
        self._tab_playback_state[tab] = {
            "file_path": path,
            "media_info": dict(media_info),
            "position_ms": self.engine.get_position_ms(),
            "duration_ms": self.engine.get_duration_ms(),
            "was_playing": was_playing,
            "queue": list(self.play_queue),
            "queue_index": self.queue_index,
        }
        if was_playing:
            self.engine.pause()

    def _restore_tab_playback_state(self, tab: str):
        """Restore the last in-memory session for Video or Music without a resume prompt."""
        state = self._tab_playback_state.get(tab)
        if not state:
            return

        path = state.get("file_path", "")
        media_info = dict(state.get("media_info") or {})
        is_online = bool(media_info.get("is_online"))
        if not path or (not is_online and not os.path.isfile(path)):
            self._tab_playback_state[tab] = None
            return

        self._tab_playback_state[tab] = None
        self.play_queue = list(state.get("queue") or [])
        self.queue_index = int(state.get("queue_index", -1))
        resume_ms = max(0, int(state.get("position_ms", 0) or 0))
        was_playing = bool(state.get("was_playing", False))
        current_path = getattr(self.engine, "current_path", "")
        same_item_loaded = (
            current_path
            and os.path.normcase(os.path.abspath(current_path))
            == os.path.normcase(os.path.abspath(path))
        )

        if same_item_loaded:
            if was_playing:
                self.engine.play()
            else:
                self.engine.pause()
            return

        media_info = media_info or dict(self.db.get_media_by_path(path) or {})
        self._last_saved_pos = resume_ms
        if tab == "video":
            self.engine.set_video_output(int(self.video_surface.winId()))
        self.engine.load_and_play(
            path,
            media_info,
            resume_ms=resume_ms,
            start_paused=not was_playing,
        )

    def _sync_video_action_layouts(self):
        """Apply responsive directions using the final, visible panel widths."""
        for layout_attr, panel_attr in (
            ("_video_library_actions_layout", "_video_library_panel"),
            ("_video_queue_actions_layout", "_video_queue_panel"),
        ):
            actions_layout = getattr(self, layout_attr, None)
            actions_panel = getattr(self, panel_attr, None)
            if actions_layout is None or actions_panel is None:
                continue
            panel_width = int(actions_panel.contentsRect().width())
            if panel_width <= 0:
                panel_width = int(actions_panel.width())
            if panel_width <= 0:
                continue
            direction = _video_actions_direction(panel_width)
            if actions_layout.direction() != direction:
                actions_layout.setDirection(direction)
            actions_layout.activate()

    def _schedule_video_page_layout_sync(self):
        """Coalesce first-show/page-return layout activation without a timing guess."""
        self._video_page_layout_sync_generation = (
            int(getattr(self, "_video_page_layout_sync_generation", 0)) + 1
        )
        generation = self._video_page_layout_sync_generation
        QTimer.singleShot(
            0,
            lambda token=generation: self._sync_video_page_layout(token),
        )
        return generation

    def _sync_video_page_layout(self, generation=None):
        """Finalize Video page layout, then force LibVLC onto its current HWND."""
        if (
            generation is not None
            and generation != getattr(self, "_video_page_layout_sync_generation", 0)
        ):
            return False
        if (
            getattr(self, "_shutdown_requested", False)
            or getattr(self, "_is_fullscreen", False)
            or getattr(self, "_visualizer_fullscreen", False)
            or getattr(self, "_current_page_key", "video") != "video"
        ):
            return False

        pages = getattr(self, "pages", None)
        page = getattr(self, "_video_page", None)
        surface = getattr(self, "video_surface", None)
        if pages is None or page is None or surface is None or pages.currentIndex() != 0:
            return False

        # Activate from the outermost owner into the page so the first show and
        # every Music -> Video return use the same settled layout geometry.
        owners = (
            self.centralWidget(),
            getattr(self, "main_content", None),
            getattr(self, "_right_col_layout", None),
            pages,
            page,
        )
        for owner in owners:
            layout = owner if hasattr(owner, "activate") else (
                owner.layout() if owner is not None else None
            )
            if layout is not None:
                layout.activate()

        self._sync_video_action_layouts()
        surface.updateGeometry()
        if not surface.isVisible():
            surface.show()
        surface.raise_()

        media_info = getattr(self.engine, "current_media_info", {}) or {}
        if media_info.get("media_type") == "video":
            current_path = str(getattr(self.engine, "current_path", "") or "")
            if current_path:
                # Force is intentional: LibVLC can retain the numeric HWND while
                # discarding its per-media output when a page was hidden.
                return self._reattach_video_output(
                    expected_path=current_path,
                    force=True,
                )
        return True

    def _invalidate_video_output_rebind(self) -> int:
        """Invalidate all delayed HWND callbacks scheduled for an older UI state."""
        self._video_output_rebind_generation = (
            int(getattr(self, "_video_output_rebind_generation", 0)) + 1
        )
        return self._video_output_rebind_generation

    def _reattach_video_output(self, generation=None, expected_path=None, force=False) -> bool:
        """Bind only the HWND belonging to the current page and media generation."""
        if (
            generation is not None
            and generation != getattr(self, "_video_output_rebind_generation", 0)
        ):
            return False
        if getattr(self, "_current_page_key", "video") != "video":
            return False
        if getattr(self, "_visualizer_fullscreen", False):
            return False

        surface = getattr(self, "video_surface", None)
        pages = getattr(self, "pages", None)
        if surface is None or pages is None or pages.currentIndex() != 0:
            return False

        media_info = getattr(self.engine, "current_media_info", {}) or {}
        if media_info.get("media_type") != "video":
            return False
        current_path = str(getattr(self.engine, "current_path", "") or "")
        if expected_path is not None and current_path != expected_path:
            return False

        try:
            # A hidden QStackedWidget page can recreate its native HWND when
            # shown again. Ensure the widget is exposed before asking Qt for it.
            page_layout = getattr(self, "_video_page_layout", None)
            if page_layout is not None:
                page_layout.activate()
            if not surface.isVisible():
                surface.show()
            surface.setAttribute(Qt.WA_NativeWindow, True)
            surface.raise_()
            win_id = int(surface.winId())
            if not win_id:
                return False
            bound = self.engine.set_video_output(win_id, force=force)
            if bound is False:
                return False
            surface.raise_()
            return True
        except (RuntimeError, TypeError, ValueError):
            return False

    def _on_video_surface_native_handle_changed(self):
        """Rebind after Qt shows the surface or changes its native HWND."""
        if getattr(self, "_shutdown_requested", False):
            return
        if self._is_fullscreen:
            self._queue_fullscreen_video_geometry_sync()
            return
        self._schedule_video_output_rebind(force=True)

    def _on_video_surface_geometry_changed(self):
        """Coalesce resize notifications and let Qt's layout remain sole geometry owner."""
        if self._shutdown_requested or not self._is_fullscreen:
            return
        self._queue_fullscreen_video_geometry_sync()

    def _queue_fullscreen_video_geometry_sync(self):
        if self._video_geometry_sync_pending or not self._is_fullscreen:
            return
        self._video_geometry_sync_pending = True
        QTimer.singleShot(0, self._sync_fullscreen_video_geometry)

    def _sync_fullscreen_video_geometry(self):
        self._video_geometry_sync_pending = False
        if not self._is_fullscreen:
            return
        self._bind_fullscreen_video_output()

    def _schedule_video_output_rebind(self, force=False):
        """Schedule a current-HWND bind after Qt completes the surface lifecycle."""
        generation = self._invalidate_video_output_rebind()
        if (
            getattr(self, "_current_page_key", "video") != "video"
            or getattr(self, "_visualizer_fullscreen", False)
        ):
            return generation

        media_info = getattr(self.engine, "current_media_info", {}) or {}
        if media_info.get("media_type") != "video":
            return generation
        expected_path = str(getattr(self.engine, "current_path", "") or "")
        if not expected_path:
            return generation

        # The surface's showEvent and WinIdChange events cover native-handle
        # creation/recreation. A single queued bind runs after Qt completes the
        # current page/layout event; repeated guessed delays only race stale
        # intermediate geometry and are not a synchronization mechanism.
        QTimer.singleShot(
            0,
            lambda token=generation, path=expected_path, rebind=bool(force):
                self._reattach_video_output(token, path, force=rebind),
        )
        return generation

    def switch_page(self, key: str, restore_playback: bool = True):
        mapping = {
            "video": 0, "music": 1, "online": 2, "radio": 3, "iptv": 4, "settings": 5,
        }
        titles = {
            "video": "Видео", "music": "Музыка",
            "online": "Онлайн музыка", "radio": "Онлайн радио",
            "iptv": "IPTV", "settings": "Настройки",
        }
        if key not in mapping:
            key = "video"
        if key != "music" and getattr(self, "_visualizer_fullscreen", False):
            # The visualizer is temporarily reparented into its own fullscreen
            # window. Close that host before selecting another page so no
            # music-owned native widget can survive above VideoPage.
            self.exit_visualizer_fullscreen()
        if key != self._current_page_key and (getattr(self, "_is_fullscreen", False) or getattr(self, "_iptv_fullscreen", False)):
            # Leaving the Video page while fullscreen must tear down the
            # topmost controller, restore the normal/maximized main window and
            # reinstate the saved layout before another page becomes active.
            self.exit_fullscreen()
        if key != "video":
            self._invalidate_video_output_rebind()
            self._video_page_layout_sync_generation = (
                int(getattr(self, "_video_page_layout_sync_generation", 0)) + 1
            )

        target_tab = "video" if key in ("video", "iptv") else ("music" if key in ("music", "online", "radio") else None)
        media_info = getattr(self.engine, "current_media_info", {}) or {}
        current_type = media_info.get("media_type")
        current_tab = "music" if current_type == "audio" else ("video" if current_type == "video" else None)
        if target_tab and current_tab and current_tab != target_tab:
            self._capture_tab_playback_state(current_tab)

        self.pages.setCurrentIndex(mapping[key])
        self._current_page_key = key
        if key == "music" and self._music_view_dirty:
            self._populate_music_list()
        if key == "music":
            self._populate_playlists_list()
        self.transport_bar.setVisible(key != "video")
        self.search_input.setVisible(key not in ("online", "radio", "iptv"))
        self.sort_combo.setVisible(key not in ("online", "radio", "iptv"))
        self.page_header_lbl.setText(titles[key])
        for k, btn in self.nav_buttons.items():
            btn.setProperty("active", "true" if k == key else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

        if restore_playback and target_tab and current_tab != target_tab:
            self._restore_tab_playback_state(target_tab)

        if key == "video":
            if (getattr(self.engine, "current_media_info", {}) or {}).get("provider") == "IPTV":
                QTimer.singleShot(0, self._bind_iptv_output_to_video_page)
            else:
                self._schedule_video_page_layout_sync()
            restored_info = getattr(self.engine, "current_media_info", {}) or {}
            if restored_info.get("media_type") == "video":
                # Refresh the windowed clock from LibVLC immediately on return.
                position_handler = getattr(self, "on_engine_position_changed", None)
                get_position = getattr(self.engine, "get_position_ms", None)
                get_duration = getattr(self.engine, "get_duration_ms", None)
                if callable(position_handler) and callable(get_position) and callable(get_duration):
                    position_handler(get_position(), get_duration())
        elif key == "iptv":
            QTimer.singleShot(0, self._bind_iptv_video_output)

    def _bind_iptv_video_output(self, force=True):
        if self._current_page_key != "iptv":
            return False
        if (getattr(self.engine, "current_media_info", {}) or {}).get("provider") != "IPTV":
            return False
        try:
            self.iptv_video_surface.setAttribute(Qt.WA_NativeWindow, True)
            self.iptv_video_surface.show()
            return self.engine.set_video_output(
                int(self.iptv_video_surface.winId()), force=bool(force)
            )
        except Exception:
            logger.exception("Could not bind LibVLC to IPTV video surface")
            return False

    def _bind_iptv_output_to_video_page(self):
        if self._current_page_key != "video":
            return False
        try:
            self.video_surface.setAttribute(Qt.WA_NativeWindow, True)
            self.video_surface.show()
            return self.engine.set_video_output(int(self.video_surface.winId()), force=True)
        except Exception:
            logger.exception("Could not restore the Video page output after IPTV")
            return False

    def refresh_all_views(self):
        search = self.search_input.text()
        sort_by = self.sort_combo.currentData() or "added_at_desc"
        self._populate_video_list(self.db.get_all_media("video", search, sort_by))
        self._populate_video_queue_list()

        self._music_view_dirty = True
        if self._current_page_key == "music":
            self._populate_music_list()

        self._populate_playlists_list()

        self.folders_list.clear()
        for f in self.db.get_watched_folders():
            self.folders_list.addItem(f)

    def _populate_playlists_list(self):
        """Refresh saved playlists while preserving the current selection."""
        selected = self.playlists_list.currentItem()
        selected_data = selected.data(Qt.UserRole) if selected is not None else None
        selected_id = selected_data.get("id") if isinstance(selected_data, dict) else None

        previous_block_state = self.playlists_list.blockSignals(True)
        selected_item = None
        try:
            self.playlists_list.clear()
            for playlist in self.db.get_playlists():
                row = QListWidgetItem(str(playlist.get("name") or "Без названия"))
                row.setData(Qt.UserRole, playlist)
                self.playlists_list.addItem(row)
                if selected_id is not None and playlist.get("id") == selected_id:
                    selected_item = row

            # Newly created lists appear first in database order. When there was
            # no previous selection, select the first item so the detail pane is
            # immediately useful rather than blank.
            if selected_item is None and self.playlists_list.count():
                selected_item = self.playlists_list.item(0)
            if selected_item is not None:
                self.playlists_list.setCurrentItem(selected_item)
        finally:
            self.playlists_list.blockSignals(previous_block_state)

        if selected_item is not None:
            self.on_playlist_selected(selected_item)
        else:
            self.playlist_tracks_list.clear()
            self.pl_title_lbl.setText("Выберите плейлист")

    def _populate_music_list(self):
        """Build the music rows only when the Music page is actually needed."""
        search = self.search_input.text()
        sort_by = self.sort_combo.currentData() or "added_at_desc"
        self.music_list.clear()
        source_tracks = (
            list(self._music_playlist_items)
            if self._music_playlist_items is not None
            else self.db.get_all_media("audio", search, sort_by)
        )
        if self._music_playlist_items is not None and search:
            needle = search.casefold()
            source_tracks = [
                track for track in source_tracks
                if needle in str(track.get("title", "")).casefold()
                or needle in str(track.get("artist", "")).casefold()
                or needle in str(track.get("album", "")).casefold()
                or needle in str(track.get("file_path", "")).casefold()
            ]
        # Keep tracks grouped by the source folder they were imported from.
        # Tracks without folder provenance remain in their original ungrouped section.
        grouped_tracks = {}
        for track in source_tracks:
            group_path = track.get("_music_group_path") or ""
            grouped_tracks.setdefault(group_path, []).append(track)

        for group_path, tracks in grouped_tracks.items():
            if group_path:
                group_name = tracks[0].get("_music_group_name") or os.path.basename(group_path) or group_path
                header = QListWidgetItem(f"📁  {group_name}   ·   {len(tracks)} треков")
                header.setFlags(Qt.ItemIsEnabled)
                header.setSizeHint(QSize(0, 38))
                header.setFont(QFont(header.font().family(), header.font().pointSize(), QFont.Bold))
                header.setToolTip(group_path)
                self.music_list.addItem(header)

            for track in tracks:
                title = track.get("title") or os.path.splitext(os.path.basename(track.get("file_path", "")))[0]
                artist = track.get("artist") or "Неизвестный исполнитель"
                album = track.get("album") or "Без альбома"
                duration = format_ms(int(track.get("duration_ms", 0) or 0))
                cover_path = track.get("poster_path") or ""
                if cover_path and os.path.isfile(cover_path):
                    cover_icon = QIcon(cover_path)
                elif self.logo_path and os.path.isfile(self.logo_path):
                    # Use the KRAI mark only as a fallback; real embedded/sidecar artwork takes priority.
                    cover_icon = QIcon(self.logo_path)
                else:
                    cover_icon = QIcon()

                it = QListWidgetItem(
                    cover_icon,
                    f"{title}\n{artist}   •   {album}   •   {duration}",
                )
                it.setData(Qt.UserRole, track)
                it.setSizeHint(QSize(0, 84))
                it.setToolTip(f"{title}\n{artist}\n{album}\n{track.get('file_path', '')}")
                self.music_list.addItem(it)
        self._music_view_dirty = False
        self._sync_music_list_current_track()

    def _sync_music_list_current_track(self):
        """Keep the playing row marked and visible, independently of mouse selection."""
        if not hasattr(self, "music_list"):
            return

        current_path = getattr(self.engine, "current_path", "") or ""

        def path_key(path):
            if not path:
                return ""
            return os.path.normcase(
                os.path.realpath(os.path.abspath(os.path.expanduser(str(path))))
            )

        current_key = path_key(current_path)
        active_row = None

        for index in range(self.music_list.count()):
            row = self.music_list.item(index)
            track = row.data(Qt.UserRole)
            if not isinstance(track, dict):
                # Folder headers are not playable rows; preserve their styling.
                continue

            track_path = track.get("file_path", "") or ""
            track_key = path_key(track_path)
            active = bool(current_key and track_key and track_key == current_key)

            # Some library paths may resolve through a symlink/junction. Use
            # samefile as a fallback so the playing marker follows the real file.
            if not active and current_path and track_path:
                try:
                    active = os.path.samefile(current_path, track_path)
                except (OSError, ValueError, TypeError):
                    pass

            if active:
                active_row = row

            # The delegate removes the selected/hover state for this row and
            # renders this background across the full item rectangle.
            row.setData(PlayingTrackIndicatorDelegate.PLAYING_ROLE, active)
            row.setBackground(
                PlayingTrackIndicatorDelegate.PLAYING_BACKGROUND
                if active else QColor(0, 0, 0, 0)
            )
            row.setForeground(QColor("#FFFFFF") if active else QColor("#D7DEE8"))
            font = row.font()
            font.setBold(active)
            row.setFont(font)

        # Do not change QListWidget's current/selected item here. Selection is
        # user navigation state; the playing marker is the independent row
        # background/font derived from the engine's active media path.
        if active_row is not None:
            self.music_list.scrollToItem(active_row)

    def _sync_online_list_current_track(self):
        """Mark the online result whose stream URL is currently loaded by LibVLC."""
        if not hasattr(self, "online_results_list"):
            return

        current_path = str(getattr(self.engine, "current_path", "") or "")
        active_row = None
        for index in range(self.online_results_list.count()):
            row = self.online_results_list.item(index)
            track = row.data(Qt.UserRole)
            if not isinstance(track, dict):
                continue

            stream_path = str(
                track.get("stream_url") or track.get("file_path") or ""
            )
            active = bool(current_path and stream_path == current_path)
            if active:
                active_row = row
            row.setBackground(QColor("#344B5C") if active else QColor(0, 0, 0, 0))
            row.setForeground(QColor("#FFFFFF") if active else QColor("#D7DEE8"))
            font = row.font()
            font.setBold(active)
            row.setFont(font)

        # Keep the playback marker visible without moving the user's selected
        # result or changing which item a subsequent Play button acts on.
        if active_row is not None:
            self.online_results_list.scrollToItem(active_row)

    def _populate_video_list(self, items: list[dict]):
        self.video_list.clear()
        for item in items:
            title = item.get("title") or os.path.splitext(
                os.path.basename(item.get("file_path", ""))
            )[0] or "Без названия"
            resolution = item.get("resolution") or item.get("codec") or "Видеофайл"
            duration = format_ms(int(item.get("duration_ms", 0) or 0))
            row = QListWidgetItem(f"▶   {title}    ·    {resolution}    ·    {duration}")
            row.setData(Qt.UserRole, item)
            row.setToolTip(item.get("file_path", ""))
            self.video_list.addItem(row)
        self._update_video_library_controls()
        self._sync_video_list_current_item()

    def _sync_video_list_current_item(self):
        """Highlight the video that the playback engine is actually showing."""
        if not hasattr(self, "video_list"):
            return

        media_info = getattr(self.engine, "current_media_info", {}) or {}
        current_path = (
            getattr(self.engine, "current_path", "") or ""
            if media_info.get("media_type") == "video" else ""
        )
        current_key = (
            os.path.normcase(os.path.abspath(current_path))
            if current_path else ""
        )

        for index in range(self.video_list.count()):
            row = self.video_list.item(index)
            item = row.data(Qt.UserRole)
            if not isinstance(item, dict):
                continue

            item_path = item.get("file_path", "") or ""
            item_key = (
                os.path.normcase(os.path.abspath(item_path))
                if item_path else ""
            )
            active = bool(current_key and item_key == current_key)
            row.setBackground(QColor("#465568") if active else QColor(0, 0, 0, 0))
            row.setForeground(QColor("#FFFFFF") if active else QColor("#D7DEE8"))
            font = row.font()
            font.setBold(active)
            row.setFont(font)

    def _update_video_library_controls(self):
        if not hasattr(self, "video_list"):
            return
        visible_total = self.video_list.count()
        total = self.db.count_media("video")
        selected = len(self.video_list.selectedItems())
        scanner = getattr(self, "scanner", None)
        scanning = bool(
            (scanner and scanner.isRunning())
            or getattr(self, "_pending_folder_scans", [])
        )
        count_text = (
            f"{visible_total} из {total}"
            if visible_total != total
            else f"{total} видео"
        )
        self.video_library_count_lbl.setText(count_text)
        self.video_library_selection_lbl.setText(f"Выбрано: {selected}")
        self.video_select_all_btn.setText(
            "Снять выбор"
            if visible_total and selected == visible_total
            else "Выбрать всё"
        )
        self.video_select_all_btn.setEnabled(visible_total > 0 and not scanning)
        self.video_delete_selected_btn.setEnabled(selected > 0 and not scanning)
        self.video_clear_library_btn.setEnabled(total > 0 and not scanning)

    def toggle_video_library_select_all(self):
        if not self.video_list.count():
            return
        if len(self.video_list.selectedItems()) == self.video_list.count():
            self.video_list.clearSelection()
        else:
            self.video_list.selectAll()
        self._update_video_library_controls()

    def _video_library_scan_in_progress(self) -> bool:
        scanner = getattr(self, "scanner", None)
        if (
            (scanner and scanner.isRunning())
            or getattr(self, "_pending_folder_scans", [])
        ):
            QMessageBox.information(
                self,
                "Идёт сканирование",
                "Дождитесь окончания сканирования папок, затем повторите действие.",
            )
            return True
        return False

    def delete_selected_video_media(self):
        if self._video_library_scan_in_progress():
            return
        rows = self.video_list.selectedItems()
        media_ids = [
            int(item.data(Qt.UserRole).get("id"))
            for item in rows
            if isinstance(item.data(Qt.UserRole), dict)
            and item.data(Qt.UserRole).get("id") is not None
        ]
        if not media_ids:
            NeonToast(self, "Сначала выберите видео", is_error=True)
            return

        answer = QMessageBox.question(
            self,
            "Удалить выбранное видео",
            f"Убрать {len(media_ids)} видео из медиатеки?\n\n"
            "Сами видеофайлы на диске и очередь просмотра останутся без изменений.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        removed = self.db.remove_video_media(media_ids)
        self.refresh_all_views()
        NeonToast(self, f"Из медиатеки удалено: {removed}")

    def clear_video_library(self):
        if self._video_library_scan_in_progress():
            return
        count = self.db.count_media("video")
        if count <= 0:
            NeonToast(self, "Медиатека видео уже пуста")
            return

        answer = QMessageBox.question(
            self,
            "Очистить медиатеку видео",
            f"Убрать все видео ({count}) из медиатеки?\n\n"
            "Файлы на диске и отдельная очередь просмотра не удаляются. "
            "Чтобы вернуть видео в медиатеку, повторно добавьте папку или откройте файл.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        removed = self.db.clear_video_media()
        self.refresh_all_views()
        NeonToast(self, f"Медиатека очищена: удалено записей {removed}")

    def _play_video_list_item(self, row: QListWidgetItem):
        item = row.data(Qt.UserRole)
        if item:
            self.play_media_item(item)

    def _populate_video_queue_list(self):
        self.video_queue_list.clear()
        for index, item in enumerate(self._video_playlist_items, start=1):
            title = item.get("title") or os.path.splitext(os.path.basename(item.get("file_path", "")))[0]
            duration = format_ms(int(item.get("duration_ms", 0) or 0))
            row = QListWidgetItem(f"{index:02d}.   {title}    ·    {duration}")
            row.setData(Qt.UserRole, item)
            row.setToolTip(item.get("file_path", ""))
            self.video_queue_list.addItem(row)

    def _play_video_queue_item(self, row: QListWidgetItem):
        item = row.data(Qt.UserRole)
        if item:
            self.play_media_item(item, queue=list(self._video_playlist_items))

    def play_all_video_playlist(self):
        if not self._video_playlist_items:
            NeonToast(self, "Сначала добавьте папку с видео", is_error=True)
            return
        items = list(self._video_playlist_items)
        current_path = os.path.normcase(os.path.abspath(self.engine.current_path)) if self.engine.current_path else None
        first_path = os.path.normcase(os.path.abspath(items[0].get("file_path", "")))
        self.play_media_item(items[0], queue=items, prompt_resume=False)
        # Play All is an explicit start command: resume if its first item is already loaded but paused.
        if current_path == first_path and getattr(self.engine, "_last_state", "") == "paused":
            self.engine.play()

    def clear_video_playlist(self):
        self._video_playlist_items.clear()
        if (self.engine.current_media_info or {}).get("media_type") == "video":
            self.play_queue = []
            self.queue_index = -1
        self._populate_video_queue_list()
        NeonToast(self, "Очередь просмотра очищена — файлы не удалены")

    def save_current_progress(self):
        """Persist the active item's last position before a switch, pause or exit."""
        path = self.engine.current_path
        if not path:
            return
        position = self.engine.get_position_ms()
        duration = self.engine.get_duration_ms()
        if (self.engine.current_media_info or {}).get("is_online"):
            return
        if duration > 0 or position > 0:
            self.db.update_playback_progress(path, position, duration)
            self._last_saved_pos = position

    def _ask_resume_position(self, item: dict, resume_ms: int) -> tuple[bool, int]:
        duration = int(item.get("duration_ms", 0) or 0)
        if resume_ms < 5000 or (duration > 0 and resume_ms >= duration - 5000):
            return True, 0

        media_type = item.get("media_type")
        action = "просмотр" if media_type == "video" else "воспроизведение"
        dialog = QMessageBox(self)
        dialog.setWindowTitle("Продолжить с последнего места?")
        dialog.setIcon(QMessageBox.Icon.Question)
        dialog.setText(
            f"{item.get('title', 'Без названия')}\n\n"
            f"Последняя позиция: {format_ms(resume_ms)}. Продолжить {action} с неё?"
        )
        resume_button = dialog.addButton("Продолжить", QMessageBox.ButtonRole.AcceptRole)
        start_button = dialog.addButton("С начала", QMessageBox.ButtonRole.DestructiveRole)
        cancel_button = dialog.addButton("Отмена", QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(resume_button)
        dialog.exec()
        clicked = dialog.clickedButton()
        if clicked is resume_button:
            return True, resume_ms
        if clicked is start_button:
            return True, 0
        return False, 0

    def play_media_item(
        self,
        item: dict,
        queue: list[dict] | None = None,
        prompt_resume: bool = True,
    ):
        target_path = os.path.normpath(item["file_path"])
        target_tab = "video" if item.get("media_type") == "video" else "music"
        same_active_file = bool(
            self.engine.current_path
            and os.path.normcase(os.path.abspath(self.engine.current_path))
            == os.path.normcase(os.path.abspath(target_path))
        )
        # Install the requested queue before any same-file early return. Otherwise
        # clicking Play All while its first episode is already open leaves the old
        # library queue active and the visible series list cannot advance it.
        if queue is not None:
            self.play_queue = list(queue)
        if same_active_file:
            self.queue_index = next(
                (i for i, queued in enumerate(self.play_queue)
                 if os.path.normcase(os.path.abspath(queued.get("file_path", "")))
                 == os.path.normcase(os.path.abspath(target_path))),
                -1,
            )
            engine_state = getattr(self.engine, "_last_state", "")
            if engine_state in ("playing", "paused", "starting_paused"):
                self.switch_page(target_tab, restore_playback=False)
                if target_tab == "music":
                    self._sync_music_list_current_track()
                else:
                    self._sync_video_list_current_item()
                return
        if self.engine.current_path:
            self.save_current_progress()

        db_item = self.db.get_media_by_path(target_path) or item
        resume_enabled = self.db.get_setting("resume_playback", "1") == "1"
        saved_position = int(db_item.get("last_position_ms", 0) or 0) if resume_enabled else 0
        resume_ms = 0

        resume_behavior = self.db.get_setting("resume_behavior", "ask")
        if saved_position > 0 and prompt_resume:
            if resume_behavior == "resume":
                resume_ms = saved_position
            elif resume_behavior == "start":
                resume_ms = 0
                self.db.update_playback_progress(
                    target_path, 0, int(db_item.get("duration_ms", 0) or 0)
                )
            else:
                proceed, resume_ms = self._ask_resume_position(db_item, saved_position)
                if not proceed:
                    return
                if resume_ms == 0:
                    self.db.update_playback_progress(
                        target_path, 0, int(db_item.get("duration_ms", 0) or 0)
                    )
        elif saved_position > 0 and not prompt_resume:
            # Automatic queue changes start the next item at the beginning and never interrupt playback.
            resume_ms = 0

        # Save the outgoing page's session before replacing its queue or media.
        self.switch_page(target_tab, restore_playback=False)
        self._tab_playback_state[target_tab] = None

        if queue is None and not any(os.path.normcase(os.path.abspath(q["file_path"])) == os.path.normcase(os.path.abspath(target_path)) for q in self.play_queue):
            self.play_queue = self.db.get_all_media(item.get("media_type"))
        self.queue_index = -1
        for index, queued_item in enumerate(self.play_queue):
            if os.path.normcase(os.path.abspath(queued_item["file_path"])) == os.path.normcase(os.path.abspath(target_path)):
                self.queue_index = index
                break

        self._last_saved_pos = resume_ms
        crossfade_started = False
        if target_tab == "video":
            self.engine.set_video_output(int(self.video_surface.winId()))
        elif (
            self.db.get_setting("crossfade_enabled", "0") == "1"
            and self.engine.current_media_info.get("media_type") == "audio"
        ):
            crossfade_seconds = int(self.db.get_setting("crossfade_duration", "4"))
            crossfade_started = self.engine.crossfade_to(
                target_path,
                db_item,
                resume_ms=resume_ms,
                duration_ms=crossfade_seconds * 1000,
                profile=self.db.get_setting("crossfade_profile", "standard"),
            )
        self._crossfade_starting = bool(crossfade_started)
        if not crossfade_started:
            self.engine.load_and_play(target_path, db_item, resume_ms=resume_ms)
        if target_tab == "video":
            self._sync_video_list_current_item()
        self.db.mark_played(target_path)

    def play_all_music(self):
        tracks = [
            self.music_list.item(i).data(Qt.UserRole)
            for i in range(self.music_list.count())
            if self.music_list.item(i).data(Qt.UserRole)
        ]
        if tracks:
            self.play_media_item(tracks[0], queue=tracks)

    def clear_music_playlist(self):
        self._music_playlist_items = []
        if self.play_queue and self.engine.current_media_info and self.engine.current_media_info.get("media_type") == "audio":
            self.play_queue = []
            self.queue_index = -1
        self.music_list.clear()
        self.music_title_lbl.setText("Плейлист пуст")
        self.music_artist_lbl.setText("Добавьте новые песни")
        NeonToast(self, "Плейлист очищен — файлы на диске не удалены")

    def add_music_paths_to_playlist(self, paths: list[str]):
        """Add dropped audio files and every audio file inside dropped folders."""
        if self._music_playlist_items is None:
            # The Music page may not have been opened yet, so the QListWidget can
            # still be empty even though the library already contains audio tracks.
            self._music_playlist_items = [
                dict(item) for item in self.db.get_all_media("audio", "", "added_at_desc")
            ]

        audio_paths = []
        for path in paths:
            if os.path.isfile(path):
                if classify_file(path) == "audio":
                    audio_paths.append((path, "", ""))
            elif os.path.isdir(path):
                folder_path = os.path.normcase(os.path.abspath(path))
                folder_name = os.path.basename(os.path.normpath(path)) or path
                for root, dirs, filenames in os.walk(path):
                    dirs.sort(key=_natural_sort_key)
                    filenames.sort(key=_natural_sort_key)
                    for filename in filenames:
                        full_path = os.path.join(root, filename)
                        if classify_file(full_path) == "audio":
                            audio_paths.append((full_path, folder_path, folder_name))

        existing_by_path = {
            os.path.normcase(os.path.abspath(item.get("file_path", ""))): item
            for item in self._music_playlist_items
            if item.get("file_path")
        }
        added_count = 0
        for audio_path, group_path, group_name in audio_paths:
            try:
                meta = extract_metadata(audio_path)
                self.db.upsert_media(meta)
                track = dict(self.db.get_media_by_path(audio_path) or meta)
            except (OSError, ValueError):
                continue
            if group_path:
                # Preserve the source folder label on the playlist entry only;
                # no media file or database schema is changed.
                track["_music_group_path"] = group_path
                track["_music_group_name"] = group_name
            key = os.path.normcase(os.path.abspath(track.get("file_path", audio_path)))
            if key not in existing_by_path:
                self._music_playlist_items.append(track)
                existing_by_path[key] = track
                added_count += 1
            elif group_path:
                # If a song was already in the library as a loose file, importing
                # its containing folder should still give it the requested folder header.
                existing = existing_by_path[key]
                if not existing.get("_music_group_path"):
                    existing["_music_group_path"] = group_path
                    existing["_music_group_name"] = group_name

        self.refresh_all_views()
        if added_count:
            NeonToast(self, f"Добавлено песен: {added_count}")
        elif audio_paths:
            NeonToast(self, "Эти песни уже есть в плейлисте")
        else:
            NeonToast(self, "В выбранных папках не найдено аудиофайлов", is_error=True)

    def dialog_add_music_tracks(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Добавить песни в плейлист",
            "",
            "Аудиофайлы (*.mp3 *.flac *.wav *.m4a *.aac *.ogg *.opus *.wma);;Все файлы (*.*)",
        )
        if paths:
            self.add_music_paths_to_playlist(paths)

    def _is_radio_playback(self) -> bool:
        info = getattr(self.engine, "current_media_info", {}) or {}
        return info.get("provider") == "Radio Browser"

    @staticmethod
    def _is_playable_queue_item(item: dict) -> bool:
        if not isinstance(item, dict):
            return False
        if item.get("is_online"):
            stream_url = str(item.get("stream_url") or item.get("file_path") or "")
            return stream_url.startswith("https://")
        return bool(item.get("file_path"))

    def _find_queue_index_for_current_media(self) -> int:
        if KraiMainWindow._is_radio_playback(self):
            return -1
        current_path = getattr(self.engine, "current_path", "") or ""
        if not current_path:
            return -1
        current_key = os.path.normcase(os.path.abspath(current_path))
        return next(
            (
                index for index, item in enumerate(self.play_queue)
                if item.get("file_path")
                and os.path.normcase(os.path.abspath(item["file_path"])) == current_key
            ),
            -1,
        )

    def play_next(self):
        # Radio is not a song in the music queue. Its stream ending is handled
        # by the reconnect path below, never by advancing a local/online track.
        if KraiMainWindow._is_radio_playback(self) or not self.play_queue:
            return
        active_index = self._find_queue_index_for_current_media()
        if active_index >= 0:
            self.queue_index = active_index
        elif not (0 <= self.queue_index < len(self.play_queue)):
            self.queue_index = -1

        playable = [
            index for index, item in enumerate(self.play_queue)
            if KraiMainWindow._is_playable_queue_item(item)
        ]
        if not playable:
            return
        if self.shuffle_enabled and len(playable) > 1:
            candidates = [index for index in playable if index != self.queue_index]
            self.queue_index = random.choice(candidates or playable)
        else:
            playable_set = set(playable)
            next_index = next(
                (
                    (self.queue_index + step) % len(self.play_queue)
                    for step in range(1, len(self.play_queue) + 1)
                    if (self.queue_index + step) % len(self.play_queue) in playable_set
                ),
                None,
            )
            if next_index is None:
                return
            self.queue_index = next_index

        next_item = self.play_queue[self.queue_index]
        if next_item.get("is_online"):
            self.play_online_track(next_item, queue=self.play_queue)
        else:
            self.play_media_item(next_item, queue=self.play_queue, prompt_resume=False)

    def play_previous(self):
        if KraiMainWindow._is_radio_playback(self) or not self.play_queue:
            return
        active_index = self._find_queue_index_for_current_media()
        if active_index >= 0:
            self.queue_index = active_index
        playable = {
            index for index, item in enumerate(self.play_queue)
            if KraiMainWindow._is_playable_queue_item(item)
        }
        if not playable:
            return
        previous_index = next(
            (
                (self.queue_index - step) % len(self.play_queue)
                for step in range(1, len(self.play_queue) + 1)
                if (self.queue_index - step) % len(self.play_queue) in playable
            ),
            None,
        )
        if previous_index is None:
            return
        self.queue_index = previous_index
        previous_item = self.play_queue[self.queue_index]
        if previous_item.get("is_online"):
            self.play_online_track(previous_item, queue=self.play_queue)
        else:
            self.play_media_item(previous_item, queue=self.play_queue, prompt_resume=False)

    def _handle_track_finished(self, event_path: str | None = None):
        """Advance once for a natural end, regardless of which VLC end signal arrived."""
        if self.engine.crossfade_active or not self.engine.current_path:
            return
        # The LibVLC callback may be queued to the GUI thread. Ignore stale end
        # events belonging to the previous file if a new item has since started.
        if event_path:
            event_key = os.path.normcase(os.path.abspath(event_path))
            active_key = os.path.normcase(os.path.abspath(self.engine.current_path))
            if event_key != active_key:
                return
        ended_path = os.path.normcase(os.path.abspath(self.engine.current_path))
        if getattr(self, "_last_auto_advanced_path", None) == ended_path:
            return
        self._last_auto_advanced_path = ended_path

        if KraiMainWindow._is_radio_playback(self):
            self._schedule_radio_reconnect("поток завершился")
            return

        if self.repeat_mode == "one":
            self.engine.load_and_play(self.engine.current_path, self.engine.current_media_info, 0)
            return

        if (
            (self.engine.current_media_info or {}).get("media_type") == "video"
            and self.db.get_setting("auto_next_episode", "0") != "1"
        ):
            return

        if not self.play_queue:
            return

        current_index = self._find_queue_index_for_current_media()
        if current_index >= 0:
            self.queue_index = current_index
        has_next = (
            self.repeat_mode == "all"
            or (self.shuffle_enabled and len(self.play_queue) > 1)
            or self.queue_index + 1 < len(self.play_queue)
        )
        if has_next:
            self.play_next()

    def on_engine_state_changed(self, state: str):
        self._sync_video_list_current_item()
        self._sync_music_list_current_track()
        self._sync_online_list_current_track()
        media_info = getattr(self.engine, "current_media_info", {}) or {}
        if media_info.get("provider") == "Radio Browser":
            if state == "playing":
                try:
                    player = self.engine.player
                    vlc = self.engine.vlc
                    confirmed = bool(
                        player is not None
                        and vlc is not None
                        and player.get_state() == vlc.State.Playing
                    )
                except Exception:
                    logger.exception("Could not confirm resumed Radio Browser playback")
                    confirmed = False
                if confirmed:
                    self._set_radio_playing_state(True)
            elif state in ("paused", "stopped", "ended", "error"):
                self._set_radio_playing_state(False)
        # The WASAPI analyser only captures music output. Do not let video
        # playback start phase-only animation that could look like a live FFT.
        visualizer_active = (
            state == "playing" and media_info.get("media_type") == "audio"
        )
        self.visualizer.set_playback_active(visualizer_active)
        icon = "pause" if state in ("playing", "opening", "buffering") else "play"
        self.play_pause_btn.set_icon_name(icon)
        if getattr(self, "fullscreen_play_pause_btn", None):
            self.fullscreen_play_pause_btn.set_icon_name(icon)
        if getattr(self, "visualizer_fullscreen_play_pause_btn", None):
            self.visualizer_fullscreen_play_pause_btn.set_icon_name(icon)
        if state in ("paused", "ended"):
            self.save_current_progress()
        if state == "ended":
            self._handle_track_finished()

    def toggle_time_display_mode(self):
        self._show_remaining_time = not self._show_remaining_time
        mode = "remaining" if self._show_remaining_time else "elapsed"
        self.db.set_setting("time_display_mode", mode)
        current_ms = self.engine.get_position_ms()
        duration_ms = self.engine.get_duration_ms()
        time_text = format_track_position(
            current_ms, duration_ms, self._show_remaining_time
        )
        tooltip = (
            "Длительность неизвестна — показывается прошедшее время"
            if duration_ms <= 0
            else (
                "Нажмите, чтобы показать прошедшее время"
                if self._show_remaining_time
                else "Нажмите, чтобы показать оставшееся время"
            )
        )
        self.cur_time_lbl.setText(time_text)
        self.cur_time_lbl.setToolTip(tooltip)
        fullscreen_time = getattr(self, "fullscreen_cur_time_lbl", None)
        if fullscreen_time is not None:
            fullscreen_time.setText(time_text)
            fullscreen_time.setToolTip(tooltip)
        visualizer_time = getattr(self, "visualizer_fullscreen_cur_time_lbl", None)
        if visualizer_time is not None:
            visualizer_time.setText(time_text)
            visualizer_time.setToolTip(tooltip)

    def on_engine_position_changed(self, cur_ms: int, dur_ms: int):
        cur_ms = max(0, int(cur_ms))
        dur_ms = max(0, int(dur_ms))
        if dur_ms > 0:
            cur_ms = min(cur_ms, dur_ms)

        media_info = getattr(self.engine, "current_media_info", {}) or {}
        is_video = media_info.get("media_type") == "video"
        is_video_page = is_video or (
            getattr(self, "_current_page_key", "") == "video"
            and not media_info.get("media_type")
        )
        if not self._is_seeking and dur_ms > 0:
            value = max(0, min(1000, int((cur_ms / dur_ms) * 1000)))
            self.seek_slider.setValue(value)
            fullscreen_seek = getattr(self, "fullscreen_seek_slider", None)
            if fullscreen_seek is not None:
                fullscreen_seek.setValue(value)
            video_seek = getattr(self, "video_seek_slider", None)
            if video_seek is not None and is_video:
                video_seek.setValue(value)
        video_seek = getattr(self, "video_seek_slider", None)
        if video_seek is not None:
            video_seek.setEnabled(is_video and dur_ms > 0)
        if is_video_page:
            # The windowed Video-page clock is updated from this LibVLC
            # position signal even while page/media metadata is transient.
            # Seek remains disabled unless LibVLC identifies a video stream.
            self._update_video_seek_labels(cur_ms, dur_ms)

        self.cur_time_lbl.setText(
            format_track_position(cur_ms, dur_ms, self._show_remaining_time)
        )
        self.tot_time_lbl.setText(format_ms(dur_ms) if dur_ms > 0 else "—:—")
        if (
            self._ab_repeat_a_ms is not None
            and self._ab_repeat_b_ms is not None
            and cur_ms >= self._ab_repeat_b_ms
            and not self._ab_repeat_seek_in_progress
        ):
            self._ab_repeat_seek_in_progress = True
            self.engine.seek_ms(self._ab_repeat_a_ms)
        elif (
            self._ab_repeat_seek_in_progress
            and self._ab_repeat_b_ms is not None
            and cur_ms < self._ab_repeat_b_ms - 500
        ):
            self._ab_repeat_seek_in_progress = False
        if getattr(self, "fullscreen_cur_time_lbl", None):
            self.fullscreen_cur_time_lbl.setText(
                format_track_position(cur_ms, dur_ms, self._show_remaining_time)
            )
            self.fullscreen_tot_time_lbl.setText(
                format_ms(dur_ms) if dur_ms > 0 else "—:—"
            )
        visualizer_time = getattr(self, "visualizer_fullscreen_cur_time_lbl", None)
        if visualizer_time is not None:
            visualizer_time.setText(
                format_track_position(cur_ms, dur_ms, self._show_remaining_time)
            )
            self.visualizer_fullscreen_tot_time_lbl.setText(
                format_ms(dur_ms) if dur_ms > 0 else "—:—"
            )
            visualizer_seek = getattr(self, "visualizer_fullscreen_seek_slider", None)
            if visualizer_seek is not None:
                visualizer_seek.setEnabled(dur_ms > 0)
                if dur_ms > 0 and not self._is_seeking:
                    visualizer_seek.setValue(
                        max(0, min(1000, int(cur_ms * 1000 / dur_ms)))
                    )
        if (
            dur_ms > 0
            and 0 < dur_ms - cur_ms
            and not self._crossfade_starting
            and not self.engine.crossfade_active
            and self.db.get_setting("crossfade_enabled", "0") == "1"
            and self.repeat_mode != "one"
            and (self.engine.current_media_info or {}).get("media_type") == "audio"
        ):
            has_next = (
                self.repeat_mode == "all"
                or (self.shuffle_enabled and len(self.play_queue) > 1)
                or self.queue_index + 1 < len(self.play_queue)
            )
            fade_ms = max(
                1000,
                int(self.db.get_setting("crossfade_duration", "4")) * 1000,
            )
            if has_next and dur_ms - cur_ms <= fade_ms:
                self._crossfade_starting = True
                self.play_next()

        if abs(cur_ms - self._last_saved_pos) >= 5000 and self.engine.current_path:
            self._last_saved_pos = cur_ms
            self.db.update_playback_progress(self.engine.current_path, cur_ms, dur_ms)

    def on_crossfade_cancelled(self):
        self._crossfade_starting = False

    def on_engine_media_loaded(self, info: dict):
        # A new current media item begins a new natural-end de-duplication cycle.
        self._last_auto_advanced_path = None
        full_title = str(info.get("title", "Без названия"))
        self.now_title_lbl.setProperty("fullText", full_title)
        self.now_title_lbl.setToolTip(full_title)
        self.now_title_lbl.setText(full_title)
        audio_details = _format_audio_stats(info)
        self.now_sub_lbl.setProperty("fullText", audio_details)
        self.now_sub_lbl.setText(audio_details)
        self.now_sub_lbl.setToolTip(audio_details)
        self._refresh_transport_text_elision()
        self.video_meta_lbl.setText(f"🎬 {info.get('title', '')} {info.get('resolution', '')}")
        initial_duration = int(info.get("duration_ms", 0) or 0)
        self._ab_repeat_a_ms = None
        self._ab_repeat_b_ms = None
        self._ab_repeat_seek_in_progress = False
        self.cur_time_lbl.setText(format_track_position(0, initial_duration, self._show_remaining_time))
        is_video = info.get("media_type") == "video"
        if is_video and getattr(self, "_current_page_key", "") == "video":
            # load_and_play reapplies the current HWND after set_media() and
            # before play(). Once the new item is live, also audit the fullscreen
            # layout: video dimensions can change between episodes even though
            # the native VideoSurface HWND remains the same.
            if getattr(self, "_is_fullscreen", False):
                self._queue_fullscreen_video_geometry_sync()
            self._schedule_video_output_rebind()
        if getattr(self, "video_seek_slider", None):
            self.video_seek_slider.blockSignals(True)
            self.video_seek_slider.setValue(0)
            self.video_seek_slider.setEnabled(is_video and initial_duration > 0)
            self.video_seek_slider.blockSignals(False)
            self._update_video_seek_labels(0, initial_duration)
        self.tot_time_lbl.setText(format_ms(initial_duration) if initial_duration > 0 else "00:00")
        if getattr(self, "fullscreen_cur_time_lbl", None):
            self.fullscreen_cur_time_lbl.setText(
                format_track_position(0, initial_duration, self._show_remaining_time)
            )
            self.fullscreen_tot_time_lbl.setText(
                format_ms(initial_duration) if initial_duration > 0 else "—:—"
            )
        visualizer_time = getattr(self, "visualizer_fullscreen_cur_time_lbl", None)
        if visualizer_time is not None:
            visualizer_time.setText(
                format_track_position(0, initial_duration, self._show_remaining_time)
            )
            self.visualizer_fullscreen_tot_time_lbl.setText(
                format_ms(initial_duration) if initial_duration > 0 else "—:—"
            )
            self.visualizer_fullscreen_seek_slider.setEnabled(initial_duration > 0)
            self.visualizer_fullscreen_seek_slider.setValue(0)
        self.music_title_lbl.setText(info.get("title", ""))
        self.music_title_lbl.setToolTip(info.get("title", ""))
        self.music_artist_lbl.setText(audio_details)
        self.music_artist_lbl.setToolTip(audio_details)
        if getattr(self, "radio_now_playing_lbl", None):
            self._set_radio_playing_state(False)
            if info.get("provider") == "Radio Browser":
                self.radio_now_playing_lbl.setText("Сейчас играет: ожидание метаданных станции…")
            else:
                self.radio_now_playing_lbl.setText("Сейчас играет: —")
        # media_loaded fires for manual playback, automatic next-track changes,
        # and the crossfade handoff, so all paths update the same highlighted row.
        self._sync_music_list_current_track()
        self._sync_online_list_current_track()
        # The engine emits media_loaded only after LibVLC accepts the media;
        # this also covers the eventual crossfade handoff, not just the click.
        if info.get("is_online"):
            try:
                self.db.mark_online_played(info)
            except Exception:
                logger.exception("Could not persist online playback history")
        # A media_loaded signal means LibVLC accepted the item, not that an
        # internet radio stream has reached Playing. Confirm the native player
        # state before persisting history or incrementing the directory counter.
        self._radio_play_generation = getattr(self, "_radio_play_generation", 0) + 1
        self._radio_reconnect_enabled = info.get("provider") == "Radio Browser"
        self._radio_reconnect_pending = False
        if info.get("provider") == "Radio Browser":
            station = dict(self.current_radio_station or info)
            generation = self._radio_play_generation
            QTimer.singleShot(
                700,
                lambda current=station, token=generation:
                    self._confirm_radio_station_started(current, token, 0),
            )
        self._crossfade_starting = False
        if getattr(self, "fullscreen_title_lbl", None):
            self.fullscreen_title_lbl.setText(info.get("title", "KRAI PLAYER"))
        visualizer_window = getattr(self, "_visualizer_fullscreen_window", None)
        if visualizer_window and visualizer_window.isVisible():
            visualizer_window.set_now_playing(info.get("title", "Без названия"))

    def _set_radio_playing_state(self, playing: bool):
        label = getattr(self, "radio_now_playing_lbl", None)
        if label is None:
            return
        label.setProperty("playing", bool(playing))
        label.style().unpolish(label)
        label.style().polish(label)
        label.update()
        if getattr(self, "radio_play_button", None) is not None:
            self._on_radio_selection_changed()

    def _on_engine_metadata_changed(self, metadata: dict):
        if not KraiMainWindow._is_radio_playback(self):
            return
        metadata = dict(metadata or {})
        now_playing = str(metadata.get("now_playing") or "").strip()
        title = str(metadata.get("title") or now_playing).strip()
        artist = str(metadata.get("artist") or "").strip()
        album = str(metadata.get("album") or "").strip()
        station_title = str((self.current_radio_station or {}).get("title") or "").strip()

        title_is_station = bool(
            title and station_title and title.casefold() == station_title.casefold()
        )
        if now_playing and (not metadata.get("title") or title_is_station):
            if " - " in now_playing:
                parsed_artist, parsed_title = now_playing.split(" - ", 1)
                artist = artist or parsed_artist.strip()
                title = parsed_title.strip()
            else:
                title = now_playing
        if title and station_title and title.casefold() == station_title.casefold():
            title = ""
        if not title and not artist:
            self.radio_now_playing_lbl.setText(
                "Текущая композиция: метаданные не предоставлены станцией"
            )
            return
        if title and artist:
            display = f"Сейчас играет: {artist} — {title}"
        else:
            display = f"Сейчас играет: {title or artist}"
        details = []
        if album:
            details.append(f"альбом: {album}")
        genre = str(metadata.get("genre") or "").strip()
        if genre:
            details.append(f"жанр: {genre}")
        if details:
            display += " · " + " · ".join(details)
        self.radio_now_playing_lbl.setText(display)

    def _confirm_radio_station_started(
        self, station: dict, generation: int, attempt: int = 0
    ):
        if self._shutdown_requested or generation != self._radio_play_generation:
            return
        station_uuid = str(station.get("station_uuid") or "")
        current_info = getattr(self.engine, "current_media_info", {}) or {}
        if (
            current_info.get("provider") != "Radio Browser"
            or str(current_info.get("station_uuid") or current_info.get("track_id") or "")
            != station_uuid
        ):
            return

        try:
            player = self.engine.player
            vlc = self.engine.vlc
            is_actually_playing = bool(
                player is not None
                and vlc is not None
                and player.get_state() == vlc.State.Playing
            )
        except Exception:
            logger.exception("Could not confirm Radio Browser LibVLC state")
            is_actually_playing = False

        if not is_actually_playing:
            if attempt < 9:
                QTimer.singleShot(
                    1000,
                    lambda current=dict(station), token=generation, retry=attempt + 1:
                        self._confirm_radio_station_started(current, token, retry),
                )
            elif getattr(self, "radio_status_lbl", None):
                self.radio_status_lbl.setText(
                    "LibVLC не подтвердил состояние Playing; станция не записана в историю."
                )
                self._schedule_radio_reconnect("LibVLC не перешёл в Playing")
            return

        self._radio_reconnect_attempt = 0
        self._radio_reconnect_enabled = True
        self._radio_reconnect_pending = False
        self._set_radio_playing_state(True)
        if getattr(self, "radio_status_lbl", None):
            self.radio_status_lbl.setText("В эфире: " + str(station.get("title") or "Radio Browser"))
        try:
            self.radio_library.record_playback(station)
            self._refresh_radio_library_lists()
        except Exception:
            logger.exception("Could not persist Radio Browser history")

        if station_uuid:
            worker = RadioClickWorker(self.radio_provider, station_uuid, parent=self)
            worker.completed.connect(self._on_radio_click_completed)
            worker.finished.connect(
                lambda current=worker: self._cleanup_radio_click_worker(current)
            )
            self.radio_click_workers.add(worker)
            worker.start()

    def _on_engine_error(self, message: str):
        NeonToast(self, message, is_error=True)
        if KraiMainWindow._is_radio_playback(self):
            self._set_radio_playing_state(False)
            self._schedule_radio_reconnect(message)

    def _schedule_radio_reconnect(self, reason: str = ""):
        if (
            self._shutdown_requested
            or not getattr(self, "_radio_reconnect_enabled", False)
            or getattr(self, "_radio_reconnect_pending", False)
            or not KraiMainWindow._is_radio_playback(self)
        ):
            return
        station = dict(self.current_radio_station or self.engine.current_media_info or {})
        stream_url = str(station.get("stream_url") or "")
        if not stream_url.startswith(("http://", "https://")):
            return
        delays = tuple(getattr(self, "_radio_reconnect_delays", (2, 4, 8, 15, 30)))
        attempt = int(getattr(self, "_radio_reconnect_attempt", 0))
        if attempt >= len(delays):
            if getattr(self, "radio_status_lbl", None):
                self.radio_status_lbl.setText(
                    "Не удалось восстановить поток. Нажмите «Воспроизвести», чтобы попробовать снова."
                )
            logger.warning("Radio reconnect limit reached: %s", reason)
            return
        attempt += 1
        self._radio_reconnect_attempt = attempt
        generation = int(getattr(self, "_radio_play_generation", 0))
        delay_ms = max(1, int(float(delays[attempt - 1]) * 1000))
        if getattr(self, "radio_status_lbl", None):
            self.radio_status_lbl.setText(
                f"Поток прерван; повторное подключение {attempt}/{len(delays)}…"
            )
        self._radio_reconnect_pending = True
        QTimer.singleShot(
            delay_ms,
            lambda current=station, token=generation, retry=attempt:
                KraiMainWindow._retry_radio_reconnect(self, current, token, retry),
        )

    def _retry_radio_reconnect(self, station: dict, generation: int, attempt: int):
        self._radio_reconnect_pending = False
        if (
            self._shutdown_requested
            or not getattr(self, "_radio_reconnect_enabled", False)
            or generation != self._radio_play_generation
        ):
            return
        current_info = getattr(self.engine, "current_media_info", {}) or {}
        station_uuid = str(station.get("station_uuid") or "")
        if (
            current_info.get("provider") != "Radio Browser"
            or str(current_info.get("station_uuid") or current_info.get("track_id") or "")
            != station_uuid
        ):
            return
        try:
            player = self.engine.player
            vlc = self.engine.vlc
            state = player.get_state() if player is not None else None
            retryable_states = (
                vlc.State.Error, vlc.State.Ended, vlc.State.Stopped
            ) if vlc is not None else ()
        except Exception:
            logger.exception("Could not inspect LibVLC state before radio reconnect")
            return
        if state not in retryable_states:
            return
        stream_url = str(station.get("stream_url") or current_info.get("stream_url") or "")
        if not stream_url.startswith(("http://", "https://")):
            return
        logger.info("Reconnecting Radio Browser station %s (attempt %s)", station_uuid, attempt)
        self.engine.load_and_play(stream_url, dict(current_info), resume_ms=0)

    def _on_radio_click_completed(self, station_uuid: str, success: bool, error: str):
        if not success:
            logger.warning(
                "Radio Browser click counter failed for station %s: %s",
                station_uuid, error,
            )

    def _cleanup_radio_click_worker(self, worker: RadioClickWorker):
        self.radio_click_workers.discard(worker)
        worker.deleteLater()

    def on_seek_released(self):
        self._is_seeking = False
        dur = self.engine.get_duration_ms()
        if dur > 0:
            self.engine.seek_ms(int((self.seek_slider.value() / 1000.0) * dur))

    def _update_video_seek_labels(self, position_ms: int, duration_ms: int):
        position_ms = max(0, int(position_ms))
        duration_ms = max(0, int(duration_ms))
        if duration_ms > 0:
            position_ms = min(position_ms, duration_ms)
        self.video_cur_time_lbl.setText(format_ms(position_ms))
        remaining_ms = max(0, duration_ms - position_ms)
        self.video_remaining_time_lbl.setText(
            f"−{format_ms(remaining_ms)}" if duration_ms > 0 else "—:—"
        )

    def on_video_seek_moved(self, value: int):
        duration = self.engine.get_duration_ms()
        if duration > 0:
            target_ms = int((int(value) / 1000.0) * duration)
            self._update_video_seek_labels(target_ms, duration)

    def on_video_seek_released(self):
        self._is_seeking = False
        duration = self.engine.get_duration_ms()
        if duration > 0:
            target_ms = int((self.video_seek_slider.value() / 1000.0) * duration)
            self._update_video_seek_labels(target_ms, duration)
            self.engine.seek_ms(target_ms)

    def _sync_mute_buttons(self, muted: bool):
        icon = "muted" if muted else "volume"
        self.mute_btn.set_icon_name(icon)
        if getattr(self, "fullscreen_mute_btn", None):
            self.fullscreen_mute_btn.set_icon_name(icon)
        if getattr(self, "visualizer_fullscreen_mute_btn", None):
            self.visualizer_fullscreen_mute_btn.set_icon_name(icon)

    def handle_media_key(self, command):
        if command == "toggle":
            self.engine.toggle_play_pause()
            return None
        if command == "next":
            self.play_next()
            return None
        if command == "previous":
            self.play_previous()
            return None
        if command == "stop":
            if KraiMainWindow._is_radio_playback(self):
                self._radio_reconnect_enabled = False
                self._radio_reconnect_pending = False
                self._radio_play_generation += 1
            self.engine.stop()
            return None
        if command == "mute":
            KraiMainWindow.toggle_mute(self)
            show_osd_callback = getattr(self, "_show_fullscreen_volume_osd", None)
            if callable(show_osd_callback):
                show_osd_callback()
            slider = getattr(self, "vol_slider", None)
            return slider.value() if slider is not None else getattr(self, "_volume_percent", DEFAULT_VOLUME)
        slider = getattr(self, "vol_slider", None)
        current_value = (
            slider.value()
            if slider is not None
            else getattr(self, "_volume_percent", DEFAULT_VOLUME)
        )
        return KraiMainWindow._apply_volume_percent(
            self,
            int(current_value) + int(command),
            show_osd=True,
        )

    def _show_fullscreen_volume_osd(self):
        window = getattr(self, "_fullscreen_window", None)
        if not window and getattr(self, "_visualizer_fullscreen", False):
            window = getattr(self, "_visualizer_fullscreen_window", None)
        if window:
            slider = getattr(self, "vol_slider", None)
            value = (
                slider.value() if slider is not None
                else getattr(self, "_volume_percent", DEFAULT_VOLUME)
            )
            window.show_volume_indicator(
                value,
                muted=self.engine.is_muted(),
            )

    def on_volume_changed(self, val: int):
        return KraiMainWindow._apply_volume_percent(
            self,
            val,
            show_osd=bool(
                getattr(self, "_is_fullscreen", False)
                or getattr(self, "_visualizer_fullscreen", False)
            ),
        )

    def toggle_mute(self):
        endpoint = getattr(self, "_windows_volume", None)
        if endpoint is not None:
            try:
                endpoint.refresh_endpoint()
                muted = not bool(endpoint.get_muted())
                endpoint.set_muted(muted)
                self._last_windows_muted = muted
            except Exception as exc:
                logger.warning("Windows mute update failed; using LibVLC mute: %s", exc)
                KraiMainWindow._fallback_to_software_volume(self)
                endpoint = None
        if endpoint is None:
            muted = not self.engine.is_muted()
        self.engine.set_mute(muted)
        self._sync_mute_buttons(muted)
        show_osd_callback = getattr(self, "_show_fullscreen_volume_osd", None)
        if callable(show_osd_callback):
            show_osd_callback()
        return muted

    def toggle_shuffle(self):
        self.shuffle_enabled = not self.shuffle_enabled
        self.shuffle_btn.setChecked(self.shuffle_enabled)
        self.db.set_setting("shuffle", "1" if self.shuffle_enabled else "0")

    def _refresh_repeat_icon(self):
        icon = "repeat-one" if self.repeat_mode == "one" else ("repeat-all" if self.repeat_mode == "all" else "repeat")
        description = {"off": "Повтор выключен", "all": "Повтор всего списка", "one": "Повтор одного трека"}
        self.repeat_btn.set_icon_name(icon)
        self.repeat_btn.setChecked(self.repeat_mode != "off")
        self.repeat_btn.setToolTip(description.get(self.repeat_mode, "Режим повтора"))
        if getattr(self, "fullscreen_repeat_btn", None):
            self.fullscreen_repeat_btn.set_icon_name(icon)
            self.fullscreen_repeat_btn.setChecked(self.repeat_mode != "off")
            self.fullscreen_repeat_btn.setToolTip(description.get(self.repeat_mode, "Режим повтора"))
        if getattr(self, "visualizer_fullscreen_repeat_btn", None):
            self.visualizer_fullscreen_repeat_btn.set_icon_name(icon)
            self.visualizer_fullscreen_repeat_btn.setChecked(self.repeat_mode != "off")
            self.visualizer_fullscreen_repeat_btn.setToolTip(description.get(self.repeat_mode, "Режим повтора"))

    def cycle_repeat_mode(self):
        order = ["off", "all", "one"]
        self.repeat_mode = order[(order.index(self.repeat_mode) + 1) % 3]
        self.db.set_setting("repeat_mode", self.repeat_mode)
        self._refresh_repeat_icon()

    def _on_iptv_audio_track_changed(self, _index=None):
        track_id = self.iptv_audio_track_combo.currentData()
        if track_id is not None:
            self.engine.set_audio_track(int(track_id))

    def _on_iptv_subtitle_track_changed(self, _index=None):
        track_id = self.iptv_subtitle_track_combo.currentData()
        if track_id is not None:
            self.engine.set_subtitle_track(int(track_id))

    def _populate_iptv_track_choices(self, audio_tracks, sub_tracks):
        audio_combo = getattr(self, "iptv_audio_track_combo", None)
        if audio_combo is not None:
            current_audio = self.engine.get_current_audio_track()
            audio_combo.blockSignals(True)
            audio_combo.clear()
            if audio_tracks:
                for track_id, name in audio_tracks:
                    audio_combo.addItem(str(name), int(track_id))
                current_index = audio_combo.findData(int(current_audio))
                if current_index >= 0:
                    audio_combo.setCurrentIndex(current_index)
            else:
                audio_combo.addItem("Аудиодорожки не обнаружены", None)
            audio_combo.blockSignals(False)

        subtitle_combo = getattr(self, "iptv_subtitle_track_combo", None)
        if subtitle_combo is not None:
            current_subtitle = self.engine.get_current_subtitle_track()
            subtitle_combo.blockSignals(True)
            subtitle_combo.clear()
            subtitle_combo.addItem("Выключены", -1)
            for track_id, name in sub_tracks:
                subtitle_combo.addItem(str(name), int(track_id))
            current_index = subtitle_combo.findData(int(current_subtitle))
            subtitle_combo.setCurrentIndex(current_index if current_index >= 0 else 0)
            subtitle_combo.blockSignals(False)

    def on_tracks_updated(self, audio_tracks: list, sub_tracks: list):
        self.audio_track_combo.blockSignals(True)
        self.audio_track_combo.clear()
        for tid, name in audio_tracks:
            self.audio_track_combo.addItem(name, tid)
        self.audio_track_combo.blockSignals(False)

        self.sub_track_combo.blockSignals(True)
        self.sub_track_combo.clear()
        for tid, name in sub_tracks:
            self.sub_track_combo.addItem(name, tid)
        self.sub_track_combo.blockSignals(False)
        self._populate_iptv_track_choices(audio_tracks, sub_tracks)

    def show_video_context_menu(self, global_pos):
        if not self.engine.current_path:
            return

        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background: #202831;
                color: #EAF0F5;
                border: 1px solid rgba(218,230,240,0.30);
                border-radius: 10px;
                padding: 7px;
            }
            QMenu::item { padding: 8px 28px 8px 14px; border-radius: 6px; }
            QMenu::item:selected { background: #687784; color: white; }
            QMenu::item:disabled { color: #777B8D; }
            QMenu::separator { height: 1px; background: #4B5863; margin: 5px 8px; }
        """)

        play_action = menu.addAction("Пауза / Продолжить")
        play_action.triggered.connect(self.engine.toggle_play_pause)
        stop_action = menu.addAction("Остановить")
        stop_action.triggered.connect(self.engine.stop)
        menu.addSeparator()

        audio_menu = menu.addMenu("Аудиодорожка / Язык")
        audio_count = self.audio_track_combo.count()
        if audio_count:
            current_audio = self.engine.get_current_audio_track()
            for i in range(audio_count):
                track_id = self.audio_track_combo.itemData(i)
                label = self.audio_track_combo.itemText(i)
                action = audio_menu.addAction(label)
                action.setCheckable(True)
                action.setChecked(track_id == current_audio)
                action.triggered.connect(
                    lambda checked=False, tid=track_id: self.engine.set_audio_track(int(tid))
                )
        else:
            unavailable = audio_menu.addAction("Аудиодорожки не найдены")
            unavailable.setEnabled(False)

        subtitle_menu = menu.addMenu("Субтитры")
        current_subtitle = self.engine.get_current_subtitle_track()
        subtitle_off = subtitle_menu.addAction("Выключить субтитры")
        subtitle_off.setCheckable(True)
        subtitle_off.setChecked(current_subtitle == -1)
        subtitle_off.triggered.connect(lambda: self.engine.set_subtitle_track(-1))
        if self.sub_track_combo.count():
            subtitle_menu.addSeparator()
            for i in range(self.sub_track_combo.count()):
                track_id = self.sub_track_combo.itemData(i)
                label = self.sub_track_combo.itemText(i)
                action = subtitle_menu.addAction(label)
                action.setCheckable(True)
                action.setChecked(track_id == current_subtitle)
                action.triggered.connect(
                    lambda checked=False, tid=track_id: self.engine.set_subtitle_track(int(tid))
                )
        subtitle_menu.addSeparator()
        load_subtitle = subtitle_menu.addAction("Загрузить файл SRT / ASS…")
        load_subtitle.triggered.connect(self.dialog_load_subtitle)

        menu.addSeparator()
        seek_back = menu.addAction("Назад на 10 секунд")
        seek_back.triggered.connect(lambda: self.engine.seek_relative_ms(-10000))
        seek_forward = menu.addAction("Вперёд на 10 секунд")
        seek_forward.triggered.connect(lambda: self.engine.seek_relative_ms(10000))

        speed_menu = menu.addMenu("Скорость воспроизведения")
        for rate in (0.5, 0.75, 1.0, 1.25, 1.5, 2.0):
            action = speed_menu.addAction(f"{rate:g}x")
            action.setCheckable(True)
            action.setChecked(abs(self.engine.get_rate() - rate) < 0.01)
            action.triggered.connect(lambda checked=False, value=rate: self.engine.set_rate(value))

        video_tools = menu.addMenu("Инструменты видео")
        ab_menu = video_tools.addMenu("Повтор фрагмента A–B")
        set_a = ab_menu.addAction("Установить точку A")
        set_a.triggered.connect(self.set_ab_repeat_a)
        set_b = ab_menu.addAction("Установить точку B")
        set_b.triggered.connect(self.set_ab_repeat_b)
        clear_ab = ab_menu.addAction("Сбросить A–B")
        clear_ab.triggered.connect(self.clear_ab_repeat)

        frame_step = video_tools.addAction("Следующий кадр (пауза)")
        frame_step.triggered.connect(self.engine.video_next_frame)
        snapshot = video_tools.addAction("Сохранить снимок кадра…")
        snapshot.triggered.connect(self.save_video_snapshot)

        aspect_menu = video_tools.addMenu("Соотношение сторон")
        for label, aspect in (
            ("По умолчанию", None), ("16:9", "16:9"), ("4:3", "4:3"),
            ("1:1", "1:1"), ("2.35:1", "2.35:1"),
        ):
            action = aspect_menu.addAction(label)
            action.triggered.connect(
                lambda checked=False, value=aspect: self.engine.set_video_aspect_ratio(value)
            )

        zoom_menu = video_tools.addMenu("Масштаб")
        for scale in (0.5, 0.75, 1.0, 1.25, 1.5, 2.0):
            action = zoom_menu.addAction(f"{scale:g}x")
            action.triggered.connect(
                lambda checked=False, value=scale: self.engine.set_video_scale(value)
            )

        image_menu = video_tools.addMenu("Изображение")
        for key, label, maximum in (
            ("brightness", "Яркость", 2.0),
            ("contrast", "Контрастность", 2.0),
            ("saturation", "Насыщенность", 3.0),
        ):
            action = image_menu.addAction(label + "…")
            action.triggered.connect(
                lambda checked=False, k=key, title=label, high=maximum:
                    self.prompt_video_adjustment(k, title, high)
            )

        menu.addSeparator()
        fullscreen = menu.addAction("Выйти из полного экрана" if self._is_fullscreen else "На весь экран")
        fullscreen.triggered.connect(self.toggle_fullscreen)
        menu.exec(global_pos)

    def set_ab_repeat_a(self):
        if (self.engine.current_media_info or {}).get("media_type") != "video":
            return
        self._ab_repeat_a_ms = self.engine.get_position_ms()
        self._ab_repeat_b_ms = None
        self._ab_repeat_seek_in_progress = False
        NeonToast(self, f"Точка A: {format_ms(self._ab_repeat_a_ms)}")

    def set_ab_repeat_b(self):
        if (self.engine.current_media_info or {}).get("media_type") != "video":
            return
        if self._ab_repeat_a_ms is None:
            QMessageBox.information(self, "Повтор A–B", "Сначала установите точку A.")
            return
        position = self.engine.get_position_ms()
        if position <= self._ab_repeat_a_ms:
            QMessageBox.warning(self, "Повтор A–B", "Точка B должна быть позже точки A.")
            return
        self._ab_repeat_b_ms = position
        self._ab_repeat_seek_in_progress = False
        NeonToast(self, f"Повтор A–B: {format_ms(self._ab_repeat_a_ms)} — {format_ms(position)}")

    def clear_ab_repeat(self):
        self._ab_repeat_a_ms = None
        self._ab_repeat_b_ms = None
        self._ab_repeat_seek_in_progress = False
        NeonToast(self, "Повтор A–B выключен")

    def save_video_snapshot(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Сохранить снимок кадра", "KRAI_snapshot.png", "PNG (*.png)"
        )
        if not path:
            return
        if self.engine.video_take_snapshot(path):
            NeonToast(self, "Снимок кадра сохранён")
        else:
            NeonToast(self, "Не удалось сохранить снимок кадра", is_error=True)

    def prompt_video_adjustment(self, key: str, title: str, maximum: float):
        value, accepted = QInputDialog.getDouble(
            self, title, f"{title} (0.0–{maximum:.1f}):",
            1.0, 0.0, maximum, 2
        )
        if accepted and not self.engine.set_video_adjustment(key, value):
            NeonToast(self, f"Не удалось изменить: {title}", is_error=True)

    def dialog_load_subtitle(self):
        path, _ = QFileDialog.getOpenFileName(self, "Субтитры", "", "Субтитры (*.srt *.ass *.ssa *.sub *.vtt)")
        if path and self.engine.add_subtitle_file(path):
            NeonToast(self, f"Субтитры подключены: {os.path.basename(path)}")

    def _video_fullscreen_to_mini(self):
        if self._is_fullscreen:
            self.exit_fullscreen()
            # Let Qt finish reparenting the native VLC surface before resizing
            # and hiding the main content for compact mode.
            QTimer.singleShot(220, self.toggle_mini_mode)
            return
        self.toggle_mini_mode()

    def _visualizer_fullscreen_to_mini(self):
        if getattr(self, "_visualizer_fullscreen", False):
            self.exit_visualizer_fullscreen()
            QTimer.singleShot(0, self.toggle_mini_mode)
            return
        self.toggle_mini_mode()

    def toggle_fullscreen(self):
        if getattr(self, "_current_page_key", "") == "iptv":
            self.toggle_iptv_fullscreen()
            return
        if self._is_fullscreen:
            self.exit_fullscreen()
            return

        if not self.engine.current_path or not self.video_surface:
            return

        # Invalidate callbacks queued before the fullscreen layout transition.
        self._invalidate_video_output_rebind()
        logger.info(
            "Video fullscreen enter requested: main_hwnd=%s surface_hwnd=%s "
            "surface_geometry=%s parent_geometry=%s current_path=%r",
            hex(int(self.winId())),
            (hex(int(self.video_surface.winId())) if self.video_surface else None),
            (self.video_surface.geometry().getRect() if self.video_surface else None),
            (self.video_surface.parentWidget().geometry().getRect()
             if self.video_surface and self.video_surface.parentWidget() else None),
            self.engine.current_path,
        )

        # Preserve LibVLC's native HWND: never reparent VideoSurface into a
        # second top-level window. On Windows, SetParent can leave VLC's child
        # HWND floating above its former parent and make fullscreen look like
        # a detached picture. Fullscreen the existing player window instead.
        self._window_was_maximized = self.isMaximized()
        self._log_fullscreen_geometry_snapshot(
            "video-enter-before", self.video_surface, self._video_page
        )
        self._video_fullscreen_saved = {
            "right_margins": self._right_col_layout.getContentsMargins(),
            "right_spacing": self._right_col_layout.spacing(),
            "page_margins": self._video_page_layout.getContentsMargins(),
            "page_spacing": self._video_page_layout.spacing(),
            "surface_minimum_size": self.video_surface.minimumSize(),
            "surface_maximum_size": self.video_surface.maximumSize(),
            "lists_container_visible": _fullscreen_widget_visible(self._video_lists_container),
            "layout_stretch": None,
            "widgets": [],
        }
        chrome = [
            self.sidebar,
            self.page_header_lbl,
            self.scan_status_lbl,
            self.search_input,
            self.sort_combo,
            self.transport_bar,
            self.video_seek_panel,
            self._video_tools_panel,
        ]
        for widget in chrome:
            self._video_fullscreen_saved["widgets"].append(
                (widget, _fullscreen_widget_visible(widget))
            )
            widget.hide()

        self._right_col_layout.setContentsMargins(0, 0, 0, 0)
        self._right_col_layout.setSpacing(0)
        self._video_page_layout.setContentsMargins(0, 0, 0, 0)
        self._video_page_layout.setSpacing(0)
        # Remove the complete library/queue row from layout geometry
        # negotiation. Hiding only its children preserves stale row size hints
        # and can leave a large blank strip below the video on Windows.
        self._video_fullscreen_saved["layout_stretch"] = (
            _set_fullscreen_video_layout_stretch(
                self._video_page_layout, self.video_surface,
                self._video_lists_container, True,
            )
        )
        # Remove stale windowed minimum constraints from the native child surface.
        # The layout remains its sole geometry owner; no second VLC surface/window
        # is created and the original size constraints are restored on exit.
        self.video_surface.setMinimumSize(0, 0)
        self.video_surface.setMaximumSize(16777215, 16777215)
        self._video_lists_container.hide()
        self.pages.setCurrentIndex(0)
        self._current_page_key = "video"
        self._is_fullscreen = True
        self.showFullScreen()
        self.raise_()
        self.activateWindow()
        for layout_owner in (
            self.centralWidget(),
            self.main_content,
            self._right_col_layout,
            self.pages,
            self._video_page,
        ):
            layout = (
                layout_owner if hasattr(layout_owner, "activate")
                else (layout_owner.layout() if layout_owner is not None else None)
            )
            if layout is not None:
                layout.activate()
        self._right_col_layout.activate()
        self._video_page_layout.activate()

        # The video widget and its HWND stay exactly where LibVLC created them.
        self.video_surface.show()
        self.video_surface.raise_()

        # A transparent, click-through controller tracks the cursor and owns
        # the independent transport tool-window. It does not host the video.
        self._fullscreen_window = FullscreenWindow(
            self.exit_fullscreen,
            self.handle_media_key,
            parent=self,
            transparent_overlay=True,
        )
        self._fullscreen_window.setWindowTitle("KRAI PLAYER — Видео")
        # Use the actual target monitor's screen geometry. QMainWindow.geometry()
        # may still reflect the pre-fullscreen client rectangle during the
        # asynchronous Windows maximize transition, which can clip the overlay
        # and make the transport panel appear missing.
        target_screen = self.screen()
        target_geometry = (
            target_screen.geometry() if target_screen is not None
            else self.geometry()
        )
        self._fullscreen_window.setGeometry(target_geometry)
        self._fullscreen_controls = self._build_fullscreen_controls(
            self._fullscreen_window
        )
        self._fullscreen_window.set_controls_overlay(self._fullscreen_controls)
        self._fullscreen_window.show()
        self._fullscreen_window.setGeometry(target_geometry)
        self._fullscreen_window.raise_()
        self._fullscreen_window._position_controls_overlay()
        self._fullscreen_window.start_mouse_tracking()
        self._log_fullscreen_geometry_snapshot(
            "video-enter-after", self.video_surface, self._video_page
        )
        # The native WM_SIZE/Qt resize events are the synchronization source.
        # Queue one coalesced geometry audit after showFullScreen() dispatch;
        # subsequent VideoSurface resize events repeat it only when geometry changes.
        self._queue_fullscreen_video_geometry_sync()
        # Esc and Space are also handled by the global native event filter,
        # because VLC may own keyboard focus while its native surface is active.
        self._fullscreen_escape = None
        self._fullscreen_space = None

    def _log_fullscreen_geometry_snapshot(self, phase, surface, page):
        """Log Qt geometry/layout, native HWNDs and monitor DPI for fullscreen transitions."""
        def widget_state(widget):
            if widget is None:
                return None
            try:
                parent = widget.parentWidget()
                handle = int(widget.internalWinId() or 0)
                return {
                    "class": widget.metaObject().className(),
                    "name": widget.objectName(),
                    "geometry": widget.geometry().getRect(),
                    "frame_geometry": widget.frameGeometry().getRect(),
                    "contents": widget.contentsRect().getRect(),
                    "minimum": widget.minimumSize().toTuple(),
                    "maximum": widget.maximumSize().toTuple(),
                    "visible": widget.isVisible(),
                    "explicitly_hidden": widget.isHidden(),
                    "parent": parent.objectName() if parent else None,
                    "parent_geometry": parent.geometry().getRect() if parent else None,
                    "hwnd": hex(handle) if handle else None,
                }
            except (RuntimeError, TypeError, ValueError, AttributeError):
                return {"deleted_or_unavailable": True}

        def layout_state(layout):
            if layout is None:
                return None
            rows = []
            try:
                for index in range(layout.count()):
                    item = layout.itemAt(index)
                    widget = item.widget()
                    child_layout = item.layout()
                    target = widget if widget is not None else child_layout
                    rows.append({
                        "index": index,
                        "stretch": layout.stretch(index),
                        "type": "widget" if widget is not None else "layout",
                        "name": (
                            widget.objectName() if widget is not None
                            else type(child_layout).__name__ if child_layout is not None
                            else "spacer"
                        ),
                        "geometry": target.geometry().getRect() if target is not None else None,
                        "minimum": target.minimumSize().toTuple() if target is not None else None,
                        "visible": widget.isVisible() if widget is not None else None,
                        "explicitly_hidden": widget.isHidden() if widget is not None else None,
                    })
                return {
                    "geometry": layout.geometry().getRect(),
                    "minimum": layout.minimumSize().toTuple(),
                    "margins": layout.getContentsMargins(),
                    "spacing": layout.spacing(),
                    "items": rows,
                }
            except (RuntimeError, TypeError, ValueError, AttributeError):
                return {"unavailable": True}

        try:
            window = self.window()
            engine = getattr(self, "engine", None)
            player = getattr(engine, "player", None)
            screen = surface.screen() if surface is not None else None
            parent_chain = []
            parent = surface.parentWidget() if surface is not None else None
            while parent is not None and len(parent_chain) < 10:
                parent_chain.append(widget_state(parent))
                parent = parent.parentWidget()
            overlay = (
                getattr(self, "_iptv_fullscreen_window", None)
                or getattr(self, "_fullscreen_window", None)
            )
            try:
                has_vout = bool(player.has_vout()) if player is not None else None
            except Exception:
                has_vout = None
            bound_handle = int(getattr(engine, "video_widget_id", 0) or 0)
            snapshot = {
                "phase": str(phase),
                "fullscreen_flags": {
                    "video": bool(getattr(self, "_is_fullscreen", False)),
                    "iptv": bool(getattr(self, "_iptv_fullscreen", False)),
                    "main_window_fullscreen": bool(self.isFullScreen()),
                    "maximized": bool(self.isMaximized()),
                },
                "window": widget_state(window),
                "central_widget": widget_state(self.centralWidget()),
                "main_content": widget_state(getattr(self, "main_content", None)),
                "pages": widget_state(getattr(self, "pages", None)),
                "page": widget_state(page),
                "surface": widget_state(surface),
                "surface_parent_chain": parent_chain,
                "video_lists_container": widget_state(getattr(self, "_video_lists_container", None)),
                "layouts": {
                    "right": layout_state(getattr(self, "_right_col_layout", None)),
                    "video_page": layout_state(getattr(self, "_video_page_layout", None)),
                    "iptv_page": layout_state(getattr(self, "_iptv_page_layout", None)),
                },
                "fullscreen_overlay": widget_state(overlay),
                "fullscreen_controls": widget_state(
                    getattr(self, "_iptv_fullscreen_controls", None)
                    or getattr(self, "_fullscreen_controls", None)
                ),
                "libvlc": {
                    "path": getattr(engine, "current_path", None),
                    "hwnd": hex(bound_handle) if bound_handle else None,
                    "has_vout": has_vout,
                },
                "screen": {
                    "name": screen.name(),
                    "geometry": screen.geometry().getRect(),
                    "available_geometry": screen.availableGeometry().getRect(),
                    "dpr": screen.devicePixelRatio(),
                    "logical_dpi": screen.logicalDotsPerInch(),
                    "physical_dpi": screen.physicalDotsPerInch(),
                } if screen is not None else None,
            }
            logger.info("Fullscreen geometry snapshot: %s", snapshot)
        except (RuntimeError, TypeError, ValueError, AttributeError):
            logger.exception("Could not record fullscreen geometry snapshot (%s)", phase)

    def _bind_fullscreen_video_output(self):
        """Audit the final Qt layout geometry and bind only a newly-created HWND.

        The layout owns VideoSurface geometry. Calling setGeometry() here races
        QLayout activation during native WM_SIZE and can leave the VLC child
        sized for an intermediate fullscreen frame.
        """
        if not self._is_fullscreen or not self.video_surface:
            return False

        try:
            page = getattr(self, "_video_page", None)
            if page is None:
                return False

            # Activate from the outermost container down; do not compete with
            # the layout by setting VideoSurface geometry directly.
            for owner in (
                self.centralWidget(), self.main_content,
                getattr(self, "_right_col_layout", None), self.pages, page,
            ):
                layout = owner if hasattr(owner, "activate") else (
                    owner.layout() if owner is not None else None
                )
                if layout is not None:
                    layout.activate()

            target_rect = page.rect()
            surface_rect = self.video_surface.geometry()
            if target_rect.width() <= 0 or target_rect.height() <= 0:
                logger.warning(
                    "Fullscreen video sync skipped: empty page rect=%s",
                    target_rect.getRect(),
                )
                return False

            self.video_surface.setAttribute(Qt.WA_NativeWindow, True)
            win_id = int(self.video_surface.winId())
            if not win_id:
                logger.error("Fullscreen video sync failed: VideoSurface has no HWND")
                return False

            bound_hwnd = int(getattr(self.engine, "video_widget_id", 0) or 0)
            if bound_hwnd != win_id:
                if not self.engine.set_video_output(win_id):
                    logger.error(
                        "Fullscreen video HWND mismatch: surface=%#x LibVLC=%s",
                        win_id, (hex(bound_hwnd) if bound_hwnd else None),
                    )
                    return False

            global_origin = self.video_surface.mapToGlobal(QPoint(0, 0))
            screen = self.video_surface.screen()
            try:
                has_vout = bool(self.engine.player.has_vout())
            except Exception:
                has_vout = None
            geometry_matches = surface_rect == target_rect
            logger.info(
                "Fullscreen video sync: geometry_match=%s page_rect=%s "
                "surface_rect=%s surface_global=(%s,%s) main_hwnd=%s "
                "surface_hwnd=%s libvlc_hwnd=%s screen=%r screen_geometry=%s "
                "dpr=%s logical_dpi=%s physical_dpi=%s has_vout=%s",
                geometry_matches, target_rect.getRect(), surface_rect.getRect(),
                global_origin.x(), global_origin.y(),
                hex(int(self.winId())), hex(win_id),
                (hex(bound_hwnd) if bound_hwnd else None),
                (screen.name() if screen else None),
                (screen.geometry().getRect() if screen else None),
                (screen.devicePixelRatio() if screen else None),
                (screen.logicalDotsPerInch() if screen else None),
                (screen.physicalDotsPerInch() if screen else None),
                has_vout,
            )
            if not geometry_matches:
                logger.warning(
                    "Qt layout has not converged for fullscreen video: page=%s surface=%s",
                    target_rect.getRect(), surface_rect.getRect(),
                )
            return geometry_matches and bound_hwnd == win_id
        except (RuntimeError, TypeError, ValueError):
            logger.exception("Fullscreen video synchronization failed")
            return False

    def exit_fullscreen(self):
        if getattr(self, "_iptv_fullscreen", False):
            self.exit_iptv_fullscreen()
            return
        if not self._is_fullscreen:
            return

        self._log_fullscreen_geometry_snapshot(
            "video-exit-before", self.video_surface, self._video_page
        )
        logger.info(
            "Video fullscreen exit requested: main_hwnd=%s surface_hwnd=%s "
            "surface_geometry=%s libvlc_hwnd=%s current_path=%r",
            hex(int(self.winId())),
            (hex(int(self.video_surface.winId())) if self.video_surface else None),
            (self.video_surface.geometry().getRect() if self.video_surface else None),
            (hex(int(self.engine.video_widget_id))
             if getattr(self.engine, "video_widget_id", None) else None),
            self.engine.current_path,
        )
        self._is_fullscreen = False
        window = getattr(self, "_fullscreen_window", None)
        controls = getattr(self, "_fullscreen_controls", None)
        if window:
            window.stop_mouse_tracking()
            window.hide()
            window.deleteLater()
        if controls:
            controls.hide()
            controls.deleteLater()

        self._fullscreen_window = None
        self._fullscreen_escape = None
        self._fullscreen_space = None
        self._fullscreen_controls = None

        saved = getattr(self, "_video_fullscreen_saved", None) or {}
        self._right_col_layout.setContentsMargins(
            *saved.get("right_margins", (20, 16, 20, 12))
        )
        self._right_col_layout.setSpacing(saved.get("right_spacing", 14))
        self._video_page_layout.setContentsMargins(
            *saved.get("page_margins", (9, 9, 9, 9))
        )
        self._video_page_layout.setSpacing(saved.get("page_spacing", 6))
        _set_fullscreen_video_layout_stretch(
            self._video_page_layout, self.video_surface,
            self._video_lists_container, False,
            saved=saved.get("layout_stretch"),
        )
        if self.video_surface:
            minimum = saved.get("surface_minimum_size")
            maximum = saved.get("surface_maximum_size")
            if minimum is not None:
                self.video_surface.setMinimumSize(minimum)
            if maximum is not None:
                self.video_surface.setMaximumSize(maximum)
        for widget, was_visible in saved.get("widgets", []):
            widget.setVisible(bool(was_visible))
        self._video_lists_container.setVisible(
            bool(saved.get("lists_container_visible", True))
        )

        # No setParent(), winId() or LibVLC set_hwnd() round-trip is needed:
        # the playback target has remained the same native window throughout.
        self.video_surface.show()
        self.video_surface.raise_()
        # Restore the native window state before reactivating layouts. showNormal()
        # can apply normalGeometry asynchronously on Windows.
        if getattr(self, "_window_was_maximized", False):
            self.showMaximized()
        else:
            self.showNormal()
        self.raise_()
        self.activateWindow()
        self._video_fullscreen_saved = None
        # Restore the windowed layout and force a fresh bind after Qt completes
        # the post-fullscreen geometry transition.
        self._schedule_video_page_layout_sync()
        self._log_fullscreen_geometry_snapshot(
            "video-exit-queued", self.video_surface, self._video_page
        )

    def toggle_visualizer_fullscreen(self):
        if getattr(self, "_visualizer_fullscreen", False):
            self.exit_visualizer_fullscreen()
            return

        # Keep delayed video HWND callbacks from crossing a fullscreen host change.
        self._invalidate_video_output_rebind()
        # Keep the main window (including the EQ panel) out of the
        # compositor while the transparent visualizer is hosted fullscreen.
        self._visualizer_was_maximized = self.isMaximized()
        self._visualizer_layout.removeWidget(self.visualizer)
        self._visualizer_fullscreen_window = FullscreenWindow(
            self.exit_visualizer_fullscreen, self.handle_media_key, show_now_playing=True
        )
        self._visualizer_fullscreen_window.CONTROLS_HEIGHT = 232
        self._visualizer_fullscreen_window.setWindowTitle("KRAI PLAYER — Визуализатор")
        self._visualizer_fullscreen_window.setWindowFlag(Qt.FramelessWindowHint, True)
        self._visualizer_fullscreen_window.setStyleSheet("background-color: #080A10;")
        fullscreen_layout = QVBoxLayout(self._visualizer_fullscreen_window)
        fullscreen_layout.setContentsMargins(0, 0, 0, 0)
        self.visualizer.setParent(self._visualizer_fullscreen_window)
        self._visualizer_host.hide()
        self.visualizer.setMinimumSize(0, 0)
        self.visualizer.setMaximumSize(16777215, 16777215)
        fullscreen_layout.addWidget(self.visualizer, 1)
        self._visualizer_fullscreen_controls = self._build_visualizer_fullscreen_controls(
            self._visualizer_fullscreen_window
        )
        self._visualizer_fullscreen_window.set_controls_overlay(
            self._visualizer_fullscreen_controls
        )
        self._visualizer_fullscreen_escape = QShortcut(
            QKeySequence(Qt.Key_Escape),
            self._visualizer_fullscreen_window,
            activated=self.exit_visualizer_fullscreen,
        )
        self._visualizer_fullscreen = True
        self.hide()
        self._visualizer_fullscreen_window.showFullScreen()
        self._visualizer_fullscreen_window.raise_()
        self._visualizer_fullscreen_window.activateWindow()
        fullscreen_layout.activate()
        self.visualizer.show()
        self.visualizer.raise_()
        self._visualizer_fullscreen_window.set_now_playing(self.now_title_lbl.text())
        self._visualizer_fullscreen_window.start_mouse_tracking()

    def exit_visualizer_fullscreen(self):
        if not getattr(self, "_visualizer_fullscreen", False):
            return
        self._visualizer_fullscreen = False
        window = getattr(self, "_visualizer_fullscreen_window", None)
        if window:
            window.stop_mouse_tracking()
        self.visualizer.hide()
        self.visualizer.setParent(self._visualizer_host)
        self.visualizer.setMinimumSize(0, 0)
        self.visualizer.setMaximumSize(16777215, 16777215)
        restored_height = (
            self.visualizer_size_slider.value()
            if getattr(self, "visualizer_size_slider", None) else 160
        )
        self.visualizer.setFixedHeight(restored_height)
        self._visualizer_layout.insertWidget(self._visualizer_layout_index, self.visualizer)
        self._visualizer_host.setFixedHeight(restored_height)
        self._visualizer_host.show()
        self.visualizer.show()
        self.visualizer.raise_()
        if window:
            window.hide()
            window.deleteLater()
        self._visualizer_fullscreen_window = None
        self._visualizer_fullscreen_escape = None
        self._visualizer_fullscreen_controls = None
        self._visualizer_fullscreen_style_selector = None
        self.visualizer_fullscreen_cur_time_lbl = None
        self.visualizer_fullscreen_seek_slider = None
        self.visualizer_fullscreen_tot_time_lbl = None
        # Restore the player only after the fullscreen host has been closed.
        if getattr(self, "_visualizer_was_maximized", False):
            self.showMaximized()
        else:
            self.showNormal()
        self.raise_()
        self.activateWindow()
        self._visualizer_was_maximized = False

    def _get_custom_eq_presets(self) -> dict:
        try:
            stored = json.loads(self.db.get_setting("eq_custom_presets", "{}"))
        except (TypeError, ValueError):
            return {}
        if not isinstance(stored, dict):
            return {}
        valid = {}
        for name, preset in stored.items():
            if not isinstance(name, str) or not name.strip() or name in EQ_PRESETS or name == "Custom":
                continue
            if not isinstance(preset, dict) or not isinstance(preset.get("bands"), list):
                continue
            try:
                bands = [max(-20.0, min(20.0, float(v))) for v in preset["bands"][:10]]
                if len(bands) != 10:
                    continue
                preamp = max(-20.0, min(20.0, float(preset.get("preamp", 0.0))))
            except (TypeError, ValueError):
                continue
            valid[name] = {"preamp": preamp, "bands": bands}
        return valid

    def _refresh_eq_preset_combo(self, selected: str | None = None):
        if not hasattr(self, "eq_preset_combo"):
            return
        current = selected if selected is not None else self.eq_preset_combo.currentText()
        custom = self._get_custom_eq_presets()
        self.eq_preset_combo.blockSignals(True)
        self.eq_preset_combo.clear()
        for name in EQ_PRESETS:
            self.eq_preset_combo.addItem(name)
        for name in sorted(custom, key=str.casefold):
            self.eq_preset_combo.addItem(name)
        self.eq_preset_combo.addItem("Custom")
        if self.eq_preset_combo.findText(current) < 0:
            current = "Flat"
        self.eq_preset_combo.setCurrentText(current)
        self.eq_preset_combo.blockSignals(False)

    def save_eq_preset(self):
        name, accepted = QInputDialog.getText(
            self, "Сохранить пресет эквалайзера", "Название пресета:",
            QLineEdit.Normal, ""
        )
        name = name.strip()[:40]
        if not accepted or not name:
            return
        if name in EQ_PRESETS or name == "Custom":
            QMessageBox.warning(self, "Эквалайзер", "Это имя зарезервировано встроенным пресетом.")
            return
        presets = self._get_custom_eq_presets()
        if name in presets:
            answer = QMessageBox.question(
                self, "Перезаписать пресет?",
                f"Пресет «{name}» уже существует. Перезаписать его?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No
            )
            if answer != QMessageBox.Yes:
                return
        presets[name] = {
            "preamp": self.eq_preamp_slider.value() / 10.0,
            "bands": [slider.value() / 10.0 for slider in self.eq_sliders],
        }
        self.db.set_setting("eq_custom_presets", json.dumps(presets, ensure_ascii=False))
        self._refresh_eq_preset_combo(name)
        self.db.set_setting("eq_preset", name)

    def delete_eq_preset(self):
        name = self.eq_preset_combo.currentText()
        presets = self._get_custom_eq_presets()
        if name not in presets:
            QMessageBox.information(self, "Эквалайзер", "Выберите пользовательский пресет для удаления.")
            return
        answer = QMessageBox.question(
            self, "Удалить пресет?",
            f"Удалить пользовательский пресет «{name}»?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        if answer != QMessageBox.Yes:
            return
        del presets[name]
        self.db.set_setting("eq_custom_presets", json.dumps(presets, ensure_ascii=False))
        self._refresh_eq_preset_combo("Custom")
        self.db.set_setting("eq_preset", "Custom")

    def on_eq_preset_changed(self, preset_name: str):
        if preset_name in EQ_PRESETS:
            preamp, bands = EQ_PRESETS[preset_name]
        else:
            custom = self._get_custom_eq_presets().get(preset_name)
            if custom is None:
                return
            preamp, bands = custom["preamp"], custom["bands"]
        for i, val in enumerate(bands):
            self.eq_sliders[i].blockSignals(True)
            self.eq_sliders[i].setValue(int(val * 10))
            self.eq_sliders[i].blockSignals(False)
        self.eq_preamp_slider.blockSignals(True)
        self.eq_preamp_slider.setValue(int(preamp * 10))
        self.eq_preamp_slider.blockSignals(False)
        self.eq_preamp_value_label.setText(f"{preamp:+.1f} dB")
        self.engine.set_equalizer(preamp, bands)
        self.db.set_setting("eq_preset", preset_name)
        self.db.set_setting("eq_preamp", str(preamp))
        self.db.set_setting("eq_bands", json.dumps(bands))

    def on_eq_slider_moved(self, band_idx: int, db_val: float):
        bands = [sl.value() / 10.0 for sl in self.eq_sliders]
        preamp = self.eq_preamp_slider.value() / 10.0
        self.engine.set_equalizer(preamp, bands)
        self.db.set_setting("eq_preset", "Custom")
        self.db.set_setting("eq_preamp", str(preamp))
        self.db.set_setting("eq_bands", json.dumps(bands))
        self.eq_preset_combo.setCurrentText("Custom")

    def on_eq_preamp_moved(self, value: int):
        preamp = value / 10.0
        bands = [sl.value() / 10.0 for sl in self.eq_sliders]
        self.eq_preamp_value_label.setText(f"{preamp:+.1f} dB")
        self.engine.set_equalizer(preamp, bands)
        self.db.set_setting("eq_preset", "Custom")
        self.db.set_setting("eq_preamp", str(preamp))
        self.db.set_setting("eq_bands", json.dumps(bands))
        self.eq_preset_combo.setCurrentText("Custom")

    def set_online_provider_enabled(self, provider_name: str, enabled: bool):
        """Persist an individual catalog toggle without changing playback state."""
        provider = self.online_providers.get(provider_name)
        if provider is None:
            return
        if (
            provider_name == "SoundCloud"
            and not getattr(provider, "aggregation_approved", False)
        ):
            enabled = False
        self.online_provider_enabled[provider_name] = bool(enabled)
        self.db.set_setting(
            f"online_provider_enabled_{provider_name}",
            "1" if enabled else "0",
        )
        if hasattr(self, "online_provider_combo"):
            self._reload_online_providers()

    def test_online_connections(self):
        """Run one real catalog search per enabled provider; this is not a stream test."""
        if self._shutdown_requested:
            return
        if self.online_test_worker is not None and self.online_test_worker.isRunning():
            return
        enabled = {
            name: provider for name, provider in self.online_providers.items()
            if self.online_provider_enabled.get(name, True)
        }
        if not enabled:
            self.online_credentials_status_lbl.setText(
                "Нет включённых источников для проверки."
            )
            return
        self.online_credentials_status_lbl.setText(
            "Проверяем API включённых источников. Это проверяет поиск, но не звук."
        )
        self.online_credentials_status_lbl.setStyleSheet(
            "color: #AEBBC6; font-size: 10px;"
        )
        worker = OnlineSearchWorker(
            enabled, "all", "KRAI PLAYER", self, limit=1,
            timeout_seconds=35, use_cache=False
        )
        worker.results_ready.connect(self._on_online_connection_test_results)
        worker.finished.connect(self._on_online_connection_test_finished)
        self.online_test_worker = worker
        worker.start()

    def _on_online_connection_test_results(self, results: list, errors: list):
        if self._shutdown_requested:
            return
        counts = {}
        for track in results:
            name = str(getattr(track, "provider", "") or "")
            counts[name] = counts.get(name, 0) + 1
        error_names = {
            str(error).split(":", 1)[0] for error in errors
        }
        lines = []
        for name in self.online_providers:
            if not self.online_provider_enabled.get(name, True):
                continue
            if name in error_names:
                message = next(error for error in errors if error.startswith(name + ":"))
                lines.append(f"{name}: ошибка — {message.split(':', 1)[1].strip()}")
            else:
                lines.append(f"{name}: API ответил, результатов: {counts.get(name, 0)}")
        self.online_credentials_status_lbl.setText("\n".join(lines))
        self.online_credentials_status_lbl.setStyleSheet(
            "color: #B8D9C8; font-size: 10px;"
            if not errors else "color: #E8C68A; font-size: 10px;"
        )

    def _on_online_connection_test_finished(self):
        self.online_test_worker = None

    def save_online_credentials(self):
        """Store API credentials in the OS credential vault and refresh adapters."""
        values = {
            key: edit.text().strip()
            for key, edit in self.online_credential_edits.items()
            if edit.text().strip()
        }
        try:
            for key, value in values.items():
                self.online_credential_store.set(key, value)
        except Exception as exc:
            self.online_credentials_status_lbl.setText(
                f"Не удалось сохранить ключи в защищённом хранилище: {exc}"
            )
            self.online_credentials_status_lbl.setStyleSheet(
                "color: #FF9B9B; font-size: 10px;"
            )
            return False

        clear_online_search_cache()
        self._reload_online_providers()
        for edit in self.online_credential_edits.values():
            edit.clear()
        for key, edit in self.online_credential_edits.items():
            edit.setPlaceholderText(
                "Ключ сохранён — введите новый для замены"
                if self.online_credential_store.get(key) else "Не настроен"
            )
        self.online_credentials_status_lbl.setText(
            f"Сохранено ключей: {len(values)}. Значения не отображаются и не записываются в настройки приложения."
            if values else "Новые значения не введены; сохранённые ключи не изменены."
        )
        self.online_credentials_status_lbl.setStyleSheet(
            "color: #B8D9C8; font-size: 10px;"
        )
        return True

    def clear_online_credentials(self):
        try:
            self.online_credential_store.clear()
        except Exception as exc:
            self.online_credentials_status_lbl.setText(
                f"Не удалось удалить ключи из защищённого хранилища: {exc}"
            )
            self.online_credentials_status_lbl.setStyleSheet(
                "color: #FF9B9B; font-size: 10px;"
            )
            return False
        clear_online_search_cache()
        self._reload_online_providers()
        for edit in self.online_credential_edits.values():
            edit.clear()
            edit.setPlaceholderText("Не настроен")
        self.online_credentials_status_lbl.setText(
            "Сохранённые ключи удалены из системного хранилища. Переменные окружения, если они заданы, остаются активны."
        )
        self.online_credentials_status_lbl.setStyleSheet(
            "color: #B8D9C8; font-size: 10px;"
        )
        return True

    def _reload_online_providers(self):
        self.online_providers = create_online_providers(
            self.online_credential_store.load()
        )
        selected = self.online_provider_combo.currentData() or "all"
        self.online_provider_combo.clear()
        self.online_provider_combo.addItem("Все источники", "all")
        for provider_name, provider in self.online_providers.items():
            label = _online_provider_status_label(provider_name, provider)
            if not self.online_provider_enabled.get(provider_name, True):
                label += " · отключён в настройках"
            self.online_provider_combo.addItem(label, provider_name)
        selected_index = self.online_provider_combo.findData(selected)
        if selected_index >= 0:
            self.online_provider_combo.setCurrentIndex(selected_index)

    def start_online_search(self):
        if self._shutdown_requested:
            return
        query = self.online_search_input.text().strip()
        selected_genre = str(self.online_genre_combo.currentData() or "")
        selected_mood = str(self.online_mood_combo.currentData() or "")
        if not query and not selected_genre and not selected_mood:
            self.online_status_lbl.setText(
                "Введите название/исполнителя или выберите жанр/настроение."
            )
            return
        if self.online_worker is not None and self.online_worker.isRunning():
            return
        provider_key = self.online_provider_combo.currentData() or "all"
        enabled_providers = {
            name: provider for name, provider in self.online_providers.items()
            if self.online_provider_enabled.get(name, True)
        }
        if provider_key != "all" and provider_key not in enabled_providers:
            self.online_status_lbl.setText("Этот источник отключён в настройках.")
            return
        if not enabled_providers:
            self.online_status_lbl.setText("Нет включённых онлайн-источников.")
            return
        self.online_search_button.setEnabled(False)
        self.online_cancel_button.setEnabled(True)
        active_filters = []
        if selected_genre:
            active_filters.append(f"жанр: {selected_genre}")
        if selected_mood:
            active_filters.append(f"настроение: {selected_mood}")
        suffix = " · " + ", ".join(active_filters) if active_filters else ""
        self.online_status_lbl.setText("Ищем музыку в выбранных источниках…" + suffix)
        self.online_results_list.clear()
        search_filters = {
            "genre": selected_genre,
            "mood": selected_mood,
            "match_field": str(self.online_search_field_combo.currentData() or "any"),
        }
        self._online_query = query
        self._online_provider_key = provider_key
        self._online_search_filters = dict(search_filters)
        self._online_page_index = 0
        self.online_next_page_button.setEnabled(False)
        worker = OnlineSearchWorker(
            enabled_providers, provider_key, query, self,
            filters=search_filters,
            page=0,
        )
        worker.results_ready.connect(self._on_online_results_ready)
        worker.finished.connect(self._on_online_search_finished)
        self.online_worker = worker
        worker.start()

    def load_next_online_page(self):
        if self._shutdown_requested:
            return
        if self.online_worker is not None and self.online_worker.isRunning():
            return
        if not str(getattr(self, "_online_query", "")).strip() and not (
            getattr(self, "_online_search_filters", {}).get("genre")
            or getattr(self, "_online_search_filters", {}).get("mood")
        ):
            return
        enabled_providers = {
            name: provider for name, provider in self.online_providers.items()
            if self.online_provider_enabled.get(name, True)
        }
        provider_key = getattr(self, "_online_provider_key", "all")
        if provider_key != "all" and provider_key not in enabled_providers:
            return
        self._online_page_index = int(getattr(self, "_online_page_index", 0)) + 1
        self.online_search_button.setEnabled(False)
        self.online_cancel_button.setEnabled(True)
        self.online_next_page_button.setEnabled(False)
        self.online_status_lbl.setText(
            f"Загружаем страницу {self._online_page_index + 1} из поддерживаемых каталогов…"
        )
        worker = OnlineSearchWorker(
            enabled_providers,
            provider_key,
            getattr(self, "_online_query", ""),
            self,
            filters=getattr(self, "_online_search_filters", {}),
            page=self._online_page_index,
        )
        worker.results_ready.connect(self._on_online_results_ready)
        worker.finished.connect(self._on_online_search_finished)
        self.online_worker = worker
        worker.start()

    def _on_online_results_ready(self, results: list, errors: list):
        if self._shutdown_requested:
            return
        incoming_tracks = [
            track.as_dict() if hasattr(track, "as_dict") else dict(track)
            for track in results
        ]
        previous_tracks = (
            list(getattr(self, "online_tracks", []) or [])
            if int(getattr(self, "_online_page_index", 0)) > 0 else []
        )
        self.online_tracks = _deduplicate_online_tracks(
            previous_tracks + incoming_tracks
        )
        self.online_results_list.clear()
        for track in self.online_tracks:
            label = _online_track_display_label(track)
            item = QListWidgetItem(label)
            item.setToolTip(label)
            item.setData(Qt.UserRole, track)
            self.online_results_list.addItem(item)
            artwork_url = str(track.get("artwork_url") or "").strip()
            if artwork_url.startswith("https://"):
                self._load_online_artwork(item, artwork_url)
        # Re-apply the playing marker after rebuilding results while an online
        # stream may already be playing from the previous search.
        self._sync_online_list_current_track()
        worker = getattr(self, "online_worker", None)
        next_page_button = getattr(self, "online_next_page_button", None)
        if next_page_button is not None:
            next_page_button.setEnabled(
                bool(worker and getattr(worker, "has_more", False))
            )
        messages = [f"Найдено: {len(self.online_tracks)}"]
        if errors:
            messages.append("Источники с ошибкой: " + "; ".join(errors))
        if not self.online_tracks and not errors:
            messages.append("Подходящих лицензированных потоков не найдено.")
        if any("поиск прерван" in str(error).lower() for error in errors):
            messages.append("Поиск отменён; показаны результаты источников, успевших ответить.")
        self.online_status_lbl.setText("\n".join(messages))

    def _load_online_artwork(self, item: QListWidgetItem, artwork_url: str):
        """Fetch cover art asynchronously; never block the Qt GUI thread."""
        request = QNetworkRequest(QUrl(artwork_url))
        request.setRawHeader(b"User-Agent", b"KRAI-PLAYER/1.0")
        reply = self._online_artwork_manager.get(request)
        reply.setReadBufferSize(4 * 1024 * 1024)
        self._online_artwork_replies[reply] = {
            "item": item, "data": bytearray(), "too_large": False
        }
        reply.readyRead.connect(
            lambda current_reply=reply: self._consume_online_artwork_data(current_reply)
        )
        reply.finished.connect(
            lambda current_reply=reply: self._finish_online_artwork(current_reply)
        )

    def _consume_online_artwork_data(self, reply):
        state = self._online_artwork_replies.get(reply)
        if state is None:
            return
        state["data"].extend(bytes(reply.readAll()))
        if len(state["data"]) > 4 * 1024 * 1024:
            state["too_large"] = True
            reply.abort()

    def _finish_online_artwork(self, reply):
        state = self._online_artwork_replies.pop(reply, None)
        item = state.get("item") if state else None
        try:
            if item is None or state["too_large"] or reply.error():
                return
            state["data"].extend(bytes(reply.readAll()))
            payload = bytes(state["data"])
            if not payload:
                return
            pixmap = QPixmap()
            if not pixmap.loadFromData(payload):
                return
            if item.listWidget() is not self.online_results_list:
                return
            icon_pixmap = pixmap.scaled(
                56, 56, Qt.KeepAspectRatio, Qt.SmoothTransformation
            )
            item.setIcon(QIcon(icon_pixmap))
        except RuntimeError:
            # The user may have started a new search and cleared this row.
            logger.debug("Discarding artwork for a result row that no longer exists")
        finally:
            reply.deleteLater()

    def cancel_online_search(self):
        worker = self.online_worker
        if worker is None or not worker.isRunning():
            return
        worker.requestInterruption()
        self.online_cancel_button.setEnabled(False)
        self.online_status_lbl.setText("Отменяем поиск; уже завершившиеся источники сохранят результаты…")

    def _on_online_search_finished(self):
        worker = self.online_worker
        cache_hits = int(getattr(worker, "cache_hits", 0) or 0) if worker else 0
        self.online_search_button.setEnabled(True)
        self.online_cancel_button.setEnabled(False)
        self.online_next_page_button.setEnabled(
            bool(worker and getattr(worker, "has_more", False))
        )
        if cache_hits:
            current = self.online_status_lbl.text()
            self.online_status_lbl.setText(
                current + f"\nИз кэша получены результаты: {cache_hits} источников."
            )
        self.online_worker = None

    def _on_online_selection_changed(self):
        track = self._selected_online_track()
        attribution = str(
            track.get("attribution") or track.get("license_url") or ""
        ) if track else ""
        alternate_sources = (track or {}).get("alternate_sources") or []
        if alternate_sources:
            providers = ", ".join(dict.fromkeys(
                str(source.get("provider") or "")
                for source in alternate_sources
                if source.get("provider")
            ))
            if providers:
                attribution += f"\\nТакже найдено в: {providers}"
        self.online_attribution_lbl.setText(attribution)
        has_stream = bool(
            track and str(track.get("stream_url") or "").startswith("https://")
        )
        self.online_play_button.setEnabled(has_stream)
        self.online_queue_button.setEnabled(has_stream)
        self.online_source_button.setEnabled(bool(track and track.get("source_url")))

    def open_online_source(self):
        track = self._selected_online_track()
        source_url = str((track or {}).get("source_url") or "")
        if source_url.startswith("https://"):
            QDesktopServices.openUrl(QUrl(source_url))

    def _selected_online_track(self) -> dict | None:
        item = self.online_results_list.currentItem()
        return item.data(Qt.UserRole) if item is not None else None

    @staticmethod
    def _online_queue_item(track: dict) -> dict:
        item = dict(track)
        item["file_path"] = str(item.get("stream_url") or item.get("file_path") or "")
        item["media_type"] = "audio"
        item["is_online"] = True
        item["title"] = str(item.get("title") or "Untitled")
        item["artist"] = str(item.get("artist") or "Unknown artist")
        item["duration_ms"] = max(0, int(item.get("duration_ms", 0) or 0))
        return item

    def play_selected_online_track(self):
        track = self._selected_online_track()
        if not track:
            return
        # Metadata-only catalogue hits remain visible, but never enter the
        # transport queue where Next/Previous could get stuck on an empty URL.
        playable_queue = [
            entry for entry in self.online_tracks
            if str(entry.get("stream_url") or "").startswith("https://")
        ]
        self.play_online_track(track, queue=playable_queue)

    def queue_selected_online_track(self):
        track = self._selected_online_track()
        if track:
            self.add_online_track_to_queue(track)

    def add_online_track_to_queue(self, track: dict):
        item = self._online_queue_item(track)
        if not KraiMainWindow._is_playable_queue_item(item):
            NeonToast(self, "У источника отсутствует разрешённый HTTPS stream URL", is_error=True)
            return
        duplicate = any(
            queued.get("is_online")
            and queued.get("provider") == item.get("provider")
            and queued.get("track_id") == item.get("track_id")
            for queued in self.play_queue
        )
        if duplicate:
            NeonToast(self, "Этот онлайн-трек уже есть в очереди")
            return
        if not self.engine.current_path and not self.play_queue:
            self.play_online_track(item, queue=[item])
            return
        self.play_queue.append(item)
        NeonToast(self, "Онлайн-трек добавлен в общую очередь")

    def play_online_track(self, track: dict, queue: list[dict] | None = None):
        item = self._online_queue_item(track)
        if not item["file_path"]:
            NeonToast(self, "У источника отсутствует stream URL", is_error=True)
            return
        if queue is not None:
            normalized_queue = []
            for entry in queue:
                if entry.get("is_online"):
                    queued_online = self._online_queue_item(entry)
                    if KraiMainWindow._is_playable_queue_item(queued_online):
                        normalized_queue.append(queued_online)
                else:
                    normalized_queue.append(dict(entry))
            self.play_queue = normalized_queue
        elif not self.play_queue:
            self.play_queue = [item]
        self.queue_index = next(
            (
                index for index, queued in enumerate(self.play_queue)
                if queued.get("is_online")
                and queued.get("provider") == item.get("provider")
                and queued.get("track_id") == item.get("track_id")
            ),
            -1,
        )
        if self.queue_index < 0:
            self.play_queue.append(item)
            self.queue_index = len(self.play_queue) - 1

        self.switch_page("online", restore_playback=False)
        self._tab_playback_state["music"] = None
        self._last_saved_pos = 0
        self._last_auto_advanced_path = None
        crossfade_started = False
        if (
            self.db.get_setting("crossfade_enabled", "0") == "1"
            and self.engine.current_media_info.get("media_type") == "audio"
        ):
            crossfade_started = self.engine.crossfade_to(
                item["file_path"],
                item,
                resume_ms=0,
                duration_ms=int(self.db.get_setting("crossfade_duration", "4")) * 1000,
                profile=self.db.get_setting("crossfade_profile", "standard"),
            )
        self._crossfade_starting = bool(crossfade_started)
        if not crossfade_started:
            self.engine.load_and_play(item["file_path"], item, resume_ms=0)

    def dialog_open_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Открыть медиафайлы", "", "Медиафайлы (*.*)")
        if files:
            self.open_external_paths(files)

    def open_external_paths(self, paths: list[str]):
        if self._shutdown_requested:
            return
        added = []
        for p in paths:
            if os.path.isfile(p) and classify_file(p):
                meta = extract_metadata(p)
                self.db.restore_excluded_media(p)
                self.db.upsert_media(meta)
                added.append(self.db.get_media_by_path(p) or meta)
            elif os.path.isdir(p):
                self.db.restore_excluded_media_in_folder(p)
                self.db.add_watched_folder(p)
                self.start_folder_scan([p])
        self.refresh_all_views()
        if added:
            target = added[0]
            current_path = getattr(self.engine, "current_path", None)
            target_path = os.path.normcase(os.path.abspath(target["file_path"]))
            active_path = os.path.normcase(os.path.abspath(current_path)) if current_path else None
            if active_path and active_path != target_path:
                choice = QMessageBox(self)
                choice.setWindowTitle("Открыть другое видео")
                choice.setText(f"Уже воспроизводится:\\n{os.path.basename(current_path)}")
                choice.setInformativeText(
                    f"Что сделать с файлом «{os.path.basename(target['file_path'])}»?"
                )
                replace_button = choice.addButton("Заменить текущее", QMessageBox.AcceptRole)
                new_button = choice.addButton("Открыть отдельно", QMessageBox.ActionRole)
                choice.addButton("Отмена", QMessageBox.RejectRole)
                choice.setDefaultButton(replace_button)
                choice.exec()
                clicked = choice.clickedButton()
                if clicked is replace_button:
                    self.play_media_item(target, queue=added)
                elif clicked is new_button:
                    import subprocess
                    import sys
                    if getattr(sys, "frozen", False):
                        command = [sys.executable, "--new-instance", target["file_path"]]
                    else:
                        command = [sys.executable, sys.argv[0], "--new-instance", target["file_path"]]
                    try:
                        subprocess.Popen(command, close_fds=True)
                    except Exception as exc:
                        QMessageBox.warning(self, "Не удалось открыть отдельно", str(exc))
            else:
                self.play_media_item(target, queue=added)

    def dialog_add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Выберите папку для сканирования")
        if folder:
            self.db.restore_excluded_media_in_folder(folder)
            self.db.add_watched_folder(folder)
            self.start_folder_scan([folder])

    def dialog_add_video_folder_to_queue(self):
        folder = QFileDialog.getExistingDirectory(self, "Выберите папку с сериалом или видео")
        if not folder:
            return
        self.db.add_watched_folder(folder)
        self.start_folder_scan([folder], video_queue_folder=folder)

    def _append_video_folder_to_queue(self, folder: str):
        video_paths = []
        for root, dirs, filenames in os.walk(folder):
            dirs.sort(key=_natural_sort_key)
            for filename in filenames:
                full_path = os.path.join(root, filename)
                if classify_file(full_path) == "video":
                    video_paths.append(full_path)
        video_paths.sort(key=lambda path: _natural_sort_key(os.path.relpath(path, folder)))

        known = {
            os.path.normcase(os.path.abspath(item.get("file_path", "")))
            for item in self._video_playlist_items
        }
        added_count = 0
        for path in video_paths:
            item = self.db.get_media_by_path(path)
            if item is None:
                meta = extract_metadata(path)
                self.db.upsert_media(meta)
                item = self.db.get_media_by_path(path) or meta
            key = os.path.normcase(os.path.abspath(item.get("file_path", path)))
            if key not in known:
                self._video_playlist_items.append(item)
                known.add(key)
                added_count += 1
        self._populate_video_queue_list()
        if added_count:
            NeonToast(self, f"В очередь добавлено видео: {added_count}")
        else:
            NeonToast(self, "В этой папке нет новых видео для очереди")

    def start_folder_scan(self, folders: list[str], video_queue_folder: str | None = None):
        if self._shutdown_requested:
            return
        if self.scanner and self.scanner.isRunning():
            self._pending_folder_scans.append((list(folders), video_queue_folder))
            return
        self._active_video_queue_folder = video_queue_folder
        scan_cache = self.db.get_scan_cache()
        self.scanner = LibraryScannerWorker(folders, self, known_cache=scan_cache)
        self.scanner.batch_scanned.connect(self.db.upsert_media_batch)
        self.scanner.progress.connect(lambda pct, fn: self.scan_status_lbl.setText(f"Сканирование {pct}%: {fn}"))
        self.scanner.finished_scan.connect(self._on_folder_scan_finished)
        self.scanner.start()
        self._update_video_library_controls()

    def _on_folder_scan_finished(self, count: int):
        if self._shutdown_requested:
            self._pending_folder_scans.clear()
            return
        self.scan_status_lbl.setText(
            f"Обновлено: {count} файлов" if count else "Медиатека актуальна"
        )
        folder = self._active_video_queue_folder
        self._active_video_queue_folder = None
        if folder:
            self._append_video_folder_to_queue(folder)
        self.refresh_all_views()
        QTimer.singleShot(0, self._update_video_library_controls)
        if self._pending_folder_scans:
            folders, queue_folder = self._pending_folder_scans.pop(0)
            QTimer.singleShot(
                0,
                lambda paths=folders, queue_path=queue_folder: self.start_folder_scan(paths, queue_path),
            )

    def dialog_create_playlist(self):
        name, ok = QInputDialog.getText(self, "Новый плейлист", "Название:")
        if ok and name.strip():
            self.db.create_playlist(name.strip())
            self.refresh_all_views()

    def delete_selected_playlist(self):
        cur = self.playlists_list.currentItem()
        if cur:
            self.db.delete_playlist(cur.data(Qt.UserRole)["id"])
            self.playlist_tracks_list.clear()
            self.refresh_all_views()

    def on_playlist_selected(self, current: QListWidgetItem | None):
        if not current:
            self.pl_title_lbl.setText("Выберите плейлист")
            self.playlist_tracks_list.clear()
            return
        pl = current.data(Qt.UserRole)
        self.pl_title_lbl.setText(f"Плейлист: {pl['name']}")
        self.playlist_tracks_list.clear()
        for item in self.db.get_playlist_items(pl["id"]):
            li = QListWidgetItem(f"{item['title']} — {item['artist']}")
            li.setData(Qt.UserRole, item)
            self.playlist_tracks_list.addItem(li)

    def on_playlist_track_double_clicked(self, item: QListWidgetItem):
        track = item.data(Qt.UserRole)
        if not isinstance(track, dict) or not track.get("file_path"):
            return

        # A saved playlist is its own playback queue. Keep the database order
        # so Next/Previous and natural track completion stay inside this list.
        selected_playlist = (
            self.playlists_list.currentItem()
            if hasattr(self, "playlists_list") else None
        )
        playlist_data = (
            selected_playlist.data(Qt.UserRole)
            if selected_playlist is not None else None
        )
        queue = []
        if isinstance(playlist_data, dict) and playlist_data.get("id") is not None:
            queue = [
                entry for entry in self.db.get_playlist_items(playlist_data["id"])
                if isinstance(entry, dict) and entry.get("file_path")
            ]

        target_key = os.path.normcase(os.path.abspath(track["file_path"]))
        if not any(
            os.path.normcase(os.path.abspath(entry["file_path"])) == target_key
            for entry in queue
        ):
            queue.append(track)
        self.play_media_item(track, queue=queue)

    def on_music_item_double_clicked(self, item: QListWidgetItem):
        # A single click only changes the visual selection. Playback is
        # deliberately started exclusively by the double-click signal.
        track = item.data(Qt.UserRole)
        if not isinstance(track, dict) or not track.get("file_path"):
            return

        # Folder headers/group rows have no playable payload; keep them out
        # of the playback queue so next/previous navigation stays on tracks.
        tracks = []
        for index in range(self.music_list.count()):
            row = self.music_list.item(index)
            payload = row.data(Qt.UserRole)
            if isinstance(payload, dict) and payload.get("file_path"):
                tracks.append(payload)

        self.play_media_item(track, queue=tracks)

    def dialog_add_item_to_playlist(self, item: dict):
        pls = self.db.get_playlists()
        if not pls:
            name, ok = QInputDialog.getText(self, "Создать плейлист", "Введите название:")
            if not ok or not name.strip():
                return
            pl_id = self.db.create_playlist(name.strip())
        else:
            chosen, ok = QInputDialog.getItem(self, "Плейлист", "Выберите плейлист:", [p["name"] for p in pls], 0, False)
            if not ok:
                return
            pl_id = next(p["id"] for p in pls if p["name"] == chosen)
        self.db.add_to_playlist(pl_id, item["id"])
        self.refresh_all_views()
        NeonToast(self, f"Добавлено в плейлист: {item['title']}")

    def dialog_change_item_cover(self, item: dict):
        img, _ = QFileDialog.getOpenFileName(self, "Обложка", "", "Изображения (*.png *.jpg *.jpeg *.webp)")
        if img:
            self.db.update_poster(item["id"], img)
            self.refresh_all_views()
            NeonToast(self, "Обложка обновлена")

    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent):
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.open_external_paths(paths)

    def nativeEvent(self, eventType, message):
        command = _native_media_volume_command(message)
        if command is not None:
            self.handle_media_key(command)
            return True, 0
        return super().nativeEvent(eventType, message)

    def _active_background_workers(self):
        return [
            worker
            for worker in (
                getattr(self, "online_worker", None),
                getattr(self, "online_test_worker", None),
                getattr(self, "radio_worker", None),
                getattr(self, "_radio_check_worker", None),
                *tuple(getattr(self, "radio_click_workers", ())),
                getattr(self, "discovery_worker", None),
                getattr(self, "scanner", None),
                getattr(self, "iptv_import_worker", None),
                # Both the main visualizer and IPTV acceptance probe own WASAPI
                # QThreads. Keep the window alive until each worker emits finished.
                getattr(getattr(self, "engine", None), "_spectrum_worker", None),
                getattr(self, "iptv_audio_monitor", None),
            )
            if worker is not None and worker.isRunning()
        ]

    def _request_background_worker_shutdown(self) -> bool:
        """Keep the parent window alive until its QThreads have really stopped."""
        active = self._active_background_workers()
        if not active:
            return False

        if not self._shutdown_requested:
            self._shutdown_requested = True
            self._iptv_audio_probe_wanted = False
            self._iptv_audio_probe_restart = False
            self._pending_folder_scans.clear()
            self.setEnabled(False)
            for worker in active:
                # The online worker checks interruption between providers;
                # the scanner checks its cancellation flag while walking files.
                if worker is self.scanner or worker is getattr(self, "iptv_import_worker", None):
                    worker.cancel()
                else:
                    worker.requestInterruption()
                worker.finished.connect(self._finish_close_after_workers)

        # Close can race with a worker finishing between isRunning() and
        # signal connection. Re-check after connections and schedule a retry.
        if not self._active_background_workers():
            QTimer.singleShot(0, self.close)
        return True

    def _finish_close_after_workers(self):
        if self._shutdown_requested and not self._active_background_workers():
            self.close()

    def closeEvent(self, event):
        # Stop periodic COM polling before waiting for background workers or
        # releasing LibVLC. Re-entering closeEvent after worker shutdown is safe.
        volume_timer = getattr(self, "_volume_sync_timer", None)
        if volume_timer is not None:
            volume_timer.stop()
        volume_endpoint = getattr(self, "_windows_volume", None)
        self._windows_volume = None
        close_volume_endpoint = getattr(volume_endpoint, "close", None)
        if callable(close_volume_endpoint):
            try:
                close_volume_endpoint()
            except Exception:
                logger.exception("Could not release Windows master volume endpoint")

        if self._request_background_worker_shutdown():
            event.ignore()
            return
        # Prevent delayed startup file/folder callbacks from touching a closed
        # window after a close request that had no active worker to wait for.
        self._shutdown_requested = True
        self._pending_folder_scans.clear()
        self.save_current_progress()
        app = QCoreApplication.instance()
        if app is not None and getattr(self, "_fullscreen_input_filter", None):
            app.removeNativeEventFilter(self._fullscreen_input_filter)
        self.engine.release()
        super().closeEvent(event)
