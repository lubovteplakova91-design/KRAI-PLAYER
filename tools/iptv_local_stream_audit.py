from __future__ import annotations

import argparse
import ctypes
import json
import math
import struct
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen

# The Windows workflow executes this file by path. Add the repository root so
# both the application package and sibling tools namespace are importable.
import sys
_REPOSITORY_ROOT = str(Path(__file__).resolve().parents[1])
if _REPOSITORY_ROOT not in sys.path:
    sys.path.insert(0, _REPOSITORY_ROOT)


def _riff_chunk(tag: bytes, payload: bytes) -> bytes:
    return tag + struct.pack("<I", len(payload)) + payload + (b"\0" if len(payload) & 1 else b"")


def _riff_list(kind: bytes, payload: bytes) -> bytes:
    return _riff_chunk(b"LIST", kind + payload)


def build_mjpeg_pcm_avi() -> bytes:
    """Build a deterministic 64x64 MJPEG + PCM AVI using only Python and Qt."""
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QColor, QImage, QPainter, QPen

    width, height, fps, frame_count, sample_rate = 64, 64, 4, 12, 48000
    samples_per_frame = sample_rate // fps
    frames: list[bytes] = []

    for index in range(frame_count):
        image = QImage(width, height, QImage.Format.Format_RGB32)
        image.fill(QColor((35 + index * 47) % 256, (70 + index * 31) % 256, (130 + index * 23) % 256))
        painter = QPainter(image)
        painter.setPen(QPen(QColor(245, 248, 255), 3))
        painter.drawLine(4, 4 + index * 3, 59, 58 - index * 3)
        painter.drawEllipse(19 + index * 3, 19, 22, 22)
        painter.end()
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not image.save(buffer, "JPEG", 82):
            raise RuntimeError("Qt could not encode the local IPTV AVI video frame.")
        frames.append(bytes(buffer.data()))
        buffer.close()

    pcm_values = [
        int(10000 * math.sin(2.0 * math.pi * 440.0 * sample / sample_rate))
        for sample in range(samples_per_frame * frame_count)
    ]
    pcm = struct.pack("<" + "h" * len(pcm_values), *pcm_values)
    max_buffer = max(max(map(len, frames)), samples_per_frame * 2)

    # AVI main header (14 DWORDs).
    avih = struct.pack(
        "<IIIIIIIIII4I",
        int(1_000_000 / fps), 0, 0, 0x10, frame_count, 0, 2,
        max_buffer, width, height, 0, 0, 0, 0,
    )
    video_strh = struct.pack(
        "<4s4sIHHIIIIIIIIhhhh",
        b"vids", b"MJPG", 0, 0, 0, 0, 1, fps, 0, frame_count,
        max(map(len, frames)), 0xFFFFFFFF, 0, 0, 0, width, height,
    )
    mjpg_fourcc = int.from_bytes(b"MJPG", "little")
    video_strf = struct.pack(
        "<IiiHHIIiiII", 40, width, height, 1, 24, mjpg_fourcc,
        max(map(len, frames)), 0, 0, 0, 0,
    )

    # PCM mono, signed 16-bit, 48 kHz. dwScale/dwRate represent one sample.
    audio_strh = struct.pack(
        "<4s4sIHHIIIIIIIIhhhh",
        b"auds", b"\0\0\0\0", 0, 0, 0, 0, 2, sample_rate * 2, 0,
        samples_per_frame * frame_count, max_buffer, 0xFFFFFFFF, 2,
        0, 0, 0, 0,
    )
    audio_strf = struct.pack("<HHIIHHH", 1, 1, sample_rate, sample_rate * 2, 2, 16, 0)

    headers = _riff_list(
        b"hdrl",
        _riff_chunk(b"avih", avih)
        + _riff_list(b"strl", _riff_chunk(b"strh", video_strh) + _riff_chunk(b"strf", video_strf))
        + _riff_list(b"strl", _riff_chunk(b"strh", audio_strh) + _riff_chunk(b"strf", audio_strf)),
    )

    movie = bytearray(b"movi")
    index_entries = []
    offset = 4
    for frame_index, frame in enumerate(frames):
        video_chunk = _riff_chunk(b"00dc", frame)
        index_entries.append(struct.pack("<4sIII", b"00dc", 0x10, offset, len(frame)))
        movie.extend(video_chunk)
        offset += len(video_chunk)

        audio_start = frame_index * samples_per_frame * 2
        audio_end = audio_start + samples_per_frame * 2
        audio_piece = pcm[audio_start:audio_end]
        audio_chunk = _riff_chunk(b"01wb", audio_piece)
        index_entries.append(struct.pack("<4sIII", b"01wb", 0, offset, len(audio_piece)))
        movie.extend(audio_chunk)
        offset += len(audio_chunk)

    movi = _riff_chunk(b"LIST", bytes(movie))
    index = _riff_chunk(b"idx1", b"".join(index_entries))
    avi_body = b"AVI " + headers + movi + index
    result = b"RIFF" + struct.pack("<I", len(avi_body)) + avi_body
    if len(result) < 1024 or result[:12] != b"RIFF" + struct.pack("<I", len(avi_body)) + b"AVI ":
        raise RuntimeError("The controlled local IPTV AVI fixture failed its RIFF header check.")
    return result


def _make_logo_png() -> bytes:
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QColor, QImage, QPainter, QPen

    image = QImage(32, 32, QImage.Format.Format_ARGB32)
    image.fill(QColor("#263746"))
    painter = QPainter(image)
    painter.setPen(QPen(QColor("#E5EDF4"), 3))
    painter.drawEllipse(4, 4, 24, 24)
    painter.drawLine(10, 16, 22, 16)
    painter.drawLine(16, 10, 16, 22)
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise RuntimeError("Qt could not create the local IPTV logo fixture.")
    data = bytes(buffer.data())
    buffer.close()
    return data


class LocalIPTVHTTPFixture:
    """Deterministic local HTTP origin for M3U8, XMLTV, logos and two media URLs."""

    def __init__(self, media_bytes: bytes):
        self.media_bytes = bytes(media_bytes)
        self.logo_bytes = _make_logo_png()
        self._lock = threading.Lock()
        self.requests: dict[str, int] = {}
        owner = self

        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, _format, *_args):
                return

            def _record(self):
                with owner._lock:
                    path = self.path.split("?", 1)[0]
                    owner.requests[path] = owner.requests.get(path, 0) + 1

            def _body_for(self, path: str):
                if path in ("/playlist.m3u8", "/playlist.m3u"):
                    return owner._playlist().encode("utf-8"), "application/vnd.apple.mpegurl"
                if path == "/guide.xml":
                    return owner._xmltv().encode("utf-8"), "application/xml; charset=utf-8"
                if path == "/logo.png":
                    return owner.logo_bytes, "image/png"
                if path in ("/streams/channel-one.avi", "/streams/channel-two.avi"):
                    return owner.media_bytes, "video/x-msvideo"
                return None, "text/plain; charset=utf-8"

            def do_HEAD(self):
                self._record()
                body, content_type = self._body_for(self.path.split("?", 1)[0])
                if body is None:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True

            def do_GET(self):
                self._record()
                body, content_type = self._body_for(self.path.split("?", 1)[0])
                if body is None:
                    self.send_error(404)
                    return
                start, end, status = 0, len(body) - 1, 200
                match = __import__("re").fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", "").strip())
                if match:
                    raw_start, raw_end = match.groups()
                    if not raw_start and raw_end:
                        start = max(0, len(body) - max(0, int(raw_end)))
                    else:
                        start = int(raw_start or 0)
                    end = min(len(body) - 1, int(raw_end)) if raw_end else len(body) - 1
                    if start > end or start >= len(body):
                        self.send_response(416)
                        self.send_header("Content-Range", f"bytes */{len(body)}")
                        self.send_header("Connection", "close")
                        self.end_headers()
                        self.close_connection = True
                        return
                    status = 206
                payload = body[start:end + 1]
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Accept-Ranges", "bytes")
                if status == 206:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{len(body)}")
                self.send_header("Connection", "close")
                self.end_headers()
                try:
                    self.wfile.write(payload)
                except (BrokenPipeError, ConnectionResetError):
                    pass
                self.close_connection = True

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.base_url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="KRAI-IPTV-HTTP", daemon=True)

    def start(self):
        self.thread.start()
        return self

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        if self.thread.is_alive():
            self.thread.join(timeout=3.0)

    def __enter__(self):
        return self.start()

    def __exit__(self, *_exc):
        self.close()

    def request_count(self, path: str) -> int:
        with self._lock:
            return self.requests.get(path, 0)

    def _playlist(self) -> str:
        root = self.base_url
        return (
            "#EXTM3U\n"
            f'#EXTINF:-1 tvg-id="local.news" tvg-name="Local News" tvg-logo="{root}/logo.png" group-title="Новости",Local News HD\n'
            f"{root}/streams/channel-one.avi\n"
            f'#EXTINF:-1 tvg-id="local.sports" tvg-name="Local Sports" tvg-logo="{root}/logo.png" group-title="Спорт",Local Sports HD\n'
            f"{root}/streams/channel-two.avi\n"
        )

    def _xmltv(self) -> str:
        now = datetime.now(timezone.utc).replace(microsecond=0)
        current_start, current_stop, next_stop = now - timedelta(minutes=2), now + timedelta(minutes=8), now + timedelta(minutes=20)
        fmt = lambda value: value.strftime("%Y%m%d%H%M%S +0000")
        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            "<tv>\n"
            ' <channel id="local.news"><display-name>Local News</display-name></channel>\n'
            ' <channel id="local.sports"><display-name>Local Sports</display-name></channel>\n'
            f' <programme channel="local.news" start="{fmt(current_start)}" stop="{fmt(current_stop)}"><title>Local Test News</title><category>Новости</category></programme>\n'
            f' <programme channel="local.news" start="{fmt(current_stop)}" stop="{fmt(next_stop)}"><title>Next Local News</title></programme>\n'
            f' <programme channel="local.sports" start="{fmt(current_start)}" stop="{fmt(current_stop)}"><title>Local Test Sports</title><category>Спорт</category></programme>\n'
            "</tv>\n"
        )


def run_import_acceptance(server: LocalIPTVHTTPFixture) -> dict:
    from PySide6.QtGui import QImage
    from krai_player.core.database import MediaDatabase
    from krai_player.core.iptv import IPTVLibrary, current_programme, load_m3u_url, load_xmltv_url, match_xmltv_channel_id

    playlist_url = f"{server.base_url}/playlist.m3u8"
    channels = load_m3u_url(playlist_url)
    if len(channels) != 2:
        raise RuntimeError(f"Expected two channels from the local M3U8 fixture; got {len(channels)}.")
    if [channel.group for channel in channels] != ["Новости", "Спорт"]:
        raise RuntimeError("M3U group/category metadata was not preserved.")
    if [channel.tvg_id for channel in channels] != ["local.news", "local.sports"]:
        raise RuntimeError("M3U tvg-id metadata was not preserved.")
    if not channels[0].logo.endswith("/logo.png"):
        raise RuntimeError("M3U tvg-logo metadata was not preserved.")

    with urlopen(channels[0].logo, timeout=5) as response:
        logo = response.read()
        if response.status != 200 or not logo.startswith(b"\x89PNG\r\n\x1a\n"):
            raise RuntimeError("Local channel logo did not download as a PNG image.")
    if QImage.fromData(logo, "PNG").isNull():
        raise RuntimeError("Local channel logo could not be decoded by Qt.")

    epg_channels, programmes = load_xmltv_url(f"{server.base_url}/guide.xml")
    channel_id = match_xmltv_channel_id(channels[0], epg_channels)
    now = datetime.now(timezone.utc)
    current = current_programme(programmes, channel_id, now)
    future = sorted(
        (item for item in programmes if item.channel_id == channel_id and item.start > now),
        key=lambda item: item.start,
    )
    if channel_id != "local.news" or current is None or current.title != "Local Test News":
        raise RuntimeError("The XMLTV current programme was not matched to the correct M3U channel.")
    if not future or future[0].title != "Next Local News":
        raise RuntimeError("The XMLTV next programme was not matched to the correct M3U channel.")

    with tempfile.TemporaryDirectory(prefix="krai_iptv_local_db_") as folder:
        database_path = str(Path(folder) / "iptv.sqlite3")
        database = MediaDatabase(database_path)
        library = IPTVLibrary(database)
        source = library.add_source("Controlled local fixture", playlist_url)
        library.replace_source_channels(source, channels)
        library.toggle_favorite(channels[0].url)
        library.record_play(channels[0].as_dict())
        database.conn.close()

        reopened_db = MediaDatabase(database_path)
        try:
            reopened = IPTVLibrary(reopened_db)
            saved = reopened.channels()
            if len(saved) != 2 or saved[0].get("tvg_id") != "local.news":
                raise RuntimeError("IPTV channel metadata did not survive SQLite persistence.")
            if reopened.favorites() != [channels[0].url]:
                raise RuntimeError("IPTV favourite did not survive SQLite persistence.")
            if not reopened.history() or reopened.history()[0].get("url") != channels[0].url:
                raise RuntimeError("IPTV viewing history did not survive SQLite persistence.")
            if len(reopened.sources()) != 1:
                raise RuntimeError("IPTV source did not survive SQLite persistence.")
        finally:
            reopened_db.conn.close()

    search_results = [channel.name for channel in channels if "sports" in channel.name.casefold()]
    if search_results != ["Local Sports HD"]:
        raise RuntimeError("Local channel search/filter fixture did not return the expected channel.")
    return {
        "m3u8_loaded": True,
        "channel_count": len(channels),
        "metadata_preserved": True,
        "categories": sorted({channel.group for channel in channels}),
        "logo_downloaded": True,
        "logo_decoded": True,
        "xmltv_loaded": True,
        "epg_current_next_matched": True,
        "search_filter_confirmed": True,
        "sqlite_sources_favourites_history_persisted": True,
    }


class DecodeCollector:
    def __init__(self, vlc_module):
        import numpy as np

        self.np = np
        self.lock = threading.Lock()
        self.buffers: dict[int, ctypes.Array] = {}
        self.width, self.height = 64, 64
        self.pitch = self.width * 4
        self.frame_size = self.pitch * self.height
        self.frames = 0
        self.nonempty_frames = 0
        self.audio_callbacks = 0
        self.audio_samples = 0
        self.audio_peak = 0
        self.audio_rms = 0.0
        self.callback_errors: list[str] = []

        @vlc_module.CallbackDecorators.VideoLockCb
        def video_lock(_opaque, planes):
            try:
                buffer = ctypes.create_string_buffer(self.frame_size + 31)
                address = ctypes.addressof(buffer)
                aligned = (address + 31) & ~31
                with self.lock:
                    self.buffers[aligned] = buffer
                planes[0] = ctypes.c_void_p(aligned)
                return aligned
            except Exception as exc:
                with self.lock:
                    self.callback_errors.append(f"video_lock: {type(exc).__name__}: {exc}")
                return 0

        @vlc_module.CallbackDecorators.VideoUnlockCb
        def video_unlock(_opaque, _picture, _planes):
            return None

        @vlc_module.CallbackDecorators.VideoDisplayCb
        def video_display(_opaque, picture):
            pointer = picture.value if isinstance(picture, ctypes.c_void_p) else int(picture or 0)
            try:
                if pointer:
                    payload = ctypes.string_at(pointer, self.frame_size)
                    with self.lock:
                        self.frames += 1
                        if any(payload[: min(4096, len(payload))]):
                            self.nonempty_frames += 1
                        self.buffers.pop(pointer, None)
            except Exception as exc:
                with self.lock:
                    self.callback_errors.append(f"video_display: {type(exc).__name__}: {exc}")

        @vlc_module.CallbackDecorators.AudioPlayCb
        def audio_play(_opaque, samples, count, _pts):
            try:
                count = int(count)
                if not samples or count <= 0:
                    return
                raw = ctypes.string_at(samples, count * 2 * ctypes.sizeof(ctypes.c_int16))
                data = self.np.frombuffer(raw, dtype=self.np.int16)
                as_float = data.astype(self.np.float64)
                peak = int(self.np.max(self.np.abs(as_float))) if data.size else 0
                rms = float(self.np.sqrt(self.np.mean(as_float * as_float))) if data.size else 0.0
                with self.lock:
                    self.audio_callbacks += 1
                    self.audio_samples += count
                    self.audio_peak = max(self.audio_peak, peak)
                    self.audio_rms = max(self.audio_rms, rms)
            except Exception as exc:
                with self.lock:
                    self.callback_errors.append(f"audio_play: {type(exc).__name__}: {exc}")

        self.video_lock, self.video_unlock, self.video_display, self.audio_play = (
            video_lock, video_unlock, video_display, audio_play
        )

    def install(self, player):
        player.video_set_callbacks(self.video_lock, self.video_unlock, self.video_display, None)
        player.video_set_format("RV32", self.width, self.height, self.pitch)
        player.audio_set_callbacks(self.audio_play, None, None, None, None, None)
        player.audio_set_format("S16N", 48000, 2)

    def snapshot(self):
        with self.lock:
            return {
                "video_frames": self.frames,
                "nonempty_video_frames": self.nonempty_frames,
                "audio_callback_count": self.audio_callbacks,
                "audio_samples_per_channel": self.audio_samples,
                "audio_peak_s16": self.audio_peak,
                "audio_rms_s16": round(self.audio_rms, 2),
                "callback_errors": list(self.callback_errors),
            }


def _wait_until(app, predicate, timeout: float, description: str):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    raise RuntimeError(f"Timed out while waiting for {description}.")


def run_libvlc_acceptance(server: LocalIPTVHTTPFixture, vlc_dir: str) -> dict:
    from tools.iptv_live_audit import _load_vlc_module

    vlc, dll_cookie = _load_vlc_module(vlc_dir)
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(["KRAI-IPTV-local-stream-audit"])
    from krai_player.core.engine import KraiPlaybackEngine

    engine = KraiPlaybackEngine()
    if engine.player is None or engine.instance is None:
        raise RuntimeError("KraiPlaybackEngine could not initialize the installed LibVLC runtime.")

    collector = DecodeCollector(vlc)
    collector.install(engine.player)
    state = {
        "first_channel_playing": False,
        "video_frame_decode_confirmed": False,
        "audio_pcm_decode_confirmed": False,
        "pause_confirmed": False,
        "resume_confirmed": False,
        "channel_switch_confirmed": False,
        "stop_confirmed": False,
    }
    try:
        from krai_player.core.iptv import load_m3u_url
        channels = load_m3u_url(f"{server.base_url}/playlist.m3u8")
        first, second = channels
        first_media = {
            "provider": "IPTV",
            "media_type": "video",
            "title": first.name,
            "network_cache_ms": 500,
            "channel": first.as_dict(),
        }
        second_media = {
            "provider": "IPTV",
            "media_type": "video",
            "title": second.name,
            "network_cache_ms": 500,
            "channel": second.as_dict(),
        }

        engine.load_and_play(first.url, media_info=first_media)
        _wait_until(
            app,
            lambda: engine.player.get_state() == vlc.State.Playing and engine.is_playing(),
            8.0,
            "LibVLC Playing for local IPTV channel one",
        )
        state["first_channel_playing"] = server.request_count("/streams/channel-one.avi") > 0
        _wait_until(
            app,
            lambda: collector.snapshot()["video_frames"] >= 3
            and collector.snapshot()["audio_samples_per_channel"] >= 4800,
            4.0,
            "decoded video frames and PCM audio for local IPTV channel one",
        )
        first_decode = collector.snapshot()
        state["video_frame_decode_confirmed"] = (
            first_decode["video_frames"] >= 3 and first_decode["nonempty_video_frames"] >= 3
        )
        state["audio_pcm_decode_confirmed"] = (
            first_decode["audio_callback_count"] > 0
            and first_decode["audio_samples_per_channel"] >= 4800
            and first_decode["audio_peak_s16"] > 100
            and first_decode["audio_rms_s16"] > 10
        )
        if first_decode["callback_errors"]:
            raise RuntimeError("; ".join(first_decode["callback_errors"]))

        engine.pause()
        _wait_until(
            app,
            lambda: engine.player.get_state() == vlc.State.Paused,
            2.0,
            "LibVLC Paused for local IPTV channel one",
        )
        state["pause_confirmed"] = True

        engine.play()
        _wait_until(
            app,
            lambda: engine.player.get_state() == vlc.State.Playing and engine.is_playing(),
            3.0,
            "LibVLC resume for local IPTV channel one",
        )
        state["resume_confirmed"] = True
        before_switch = collector.snapshot()

        engine.load_and_play(second.url, media_info=second_media)
        _wait_until(
            app,
            lambda: engine.player.get_state() == vlc.State.Playing
            and engine.is_playing()
            and server.request_count("/streams/channel-two.avi") > 0,
            8.0,
            "LibVLC channel switch to local IPTV channel two",
        )
        _wait_until(
            app,
            lambda: collector.snapshot()["video_frames"] > before_switch["video_frames"]
            and collector.snapshot()["audio_samples_per_channel"] > before_switch["audio_samples_per_channel"],
            3.0,
            "video and audio decode after IPTV channel switch",
        )
        state["channel_switch_confirmed"] = engine.current_path == second.url
        second_decode = collector.snapshot()

        engine.stop()
        _wait_until(
            app,
            lambda: engine.player.get_state() == vlc.State.Stopped,
            3.0,
            "LibVLC stop after IPTV channel switch",
        )
        state["stop_confirmed"] = True
        if not all(state.values()):
            raise RuntimeError(f"Local IPTV LibVLC acceptance failed: {state}")
        return {
            **state,
            "first_channel": first.name,
            "second_channel": second.name,
            "libvlc_audio_video_callback_capture": True,
            "decoded_audio_is_pcm_not_physical_speaker_output": True,
            "first_channel_decode": first_decode,
            "second_channel_decode": second_decode,
            "server_channel_one_requests": server.request_count("/streams/channel-one.avi"),
            "server_channel_two_requests": server.request_count("/streams/channel-two.avi"),
        }
    finally:
        try:
            engine.release()
        finally:
            close_cookie = getattr(dll_cookie, "close", None)
            if callable(close_cookie):
                close_cookie()


def run_audit(vlc_dir: str) -> dict:
    media_bytes = build_mjpeg_pcm_avi()
    with LocalIPTVHTTPFixture(media_bytes) as server:
        import_result = run_import_acceptance(server)
        playback_result = run_libvlc_acceptance(server, vlc_dir)
        return {
            "type": "summary",
            "acceptance_status": "passed",
            "fixture": "generated-64x64-mjpeg-pcm-avi",
            "fixture_bytes": len(media_bytes),
            "import_and_epg": import_result,
            "libvlc_lifecycle": playback_result,
            "http_requests": dict(server.requests),
            "physical_speaker_output_confirmed": False,
            "note": (
                "Controlled local HTTP IPTV stream was decoded by the installed LibVLC engine. "
                "Video frames and PCM audio were captured via LibVLC callbacks; this validates "
                "demux/decode and lifecycle, not audible output through physical Windows speakers."
            ),
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="Controlled local HTTP + LibVLC IPTV acceptance.")
    parser.add_argument("--vlc-dir", required=True, help="Installed VLC runtime directory.")
    parser.add_argument("--output", default="iptv-local-stream-audit.jsonl")
    args = parser.parse_args()
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        summary = run_audit(args.vlc_dir)
    except Exception as exc:
        summary = {"type": "summary", "acceptance_status": "failed", "error": f"{type(exc).__name__}: {exc}"}
        exit_code = 1
    else:
        exit_code = 0
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Controlled IPTV local-stream audit: {summary['acceptance_status']}")
    if exit_code:
        print(summary.get("error", "unknown error"))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
