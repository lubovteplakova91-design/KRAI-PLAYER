"""Opt-in live IPTV diagnostics.

The public iptv-org catalogue is counted for discovery only. It is not a
retransmission licence. Live stream tests run only against a playlist explicitly
supplied as authorized by the operator. No cookies, credentials, DRM handling,
paywall circumvention or geo-restriction bypass are used.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
import tempfile
import time
import unicodedata
from pathlib import Path
from urllib.parse import urlparse


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from krai_player.core.iptv import (
    IPTVError,
    load_m3u_file,
    load_m3u_url,
    load_russian_catalog,
    load_xmltv_url,
    match_xmltv_channel_id,
    stream_url_identity,
    ALLOWED_STREAM_SCHEMES,
)


def emit(stream, **record):
    stream.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    stream.flush()


def _configure_vlc_runtime(vlc_dir, *, windows=None):
    """Prepare bundled LibVLC paths before python-vlc resolves its DLL."""
    is_windows = (os.name == "nt") if windows is None else bool(windows)
    if not is_windows or not vlc_dir:
        return None
    directory = Path(vlc_dir).resolve()
    library = directory / "libvlc.dll"
    if not library.is_file():
        raise RuntimeError(f"libvlc.dll not found in installed runtime: {library}")
    os.environ["PYTHON_VLC_MODULE_PATH"] = str(directory)
    os.environ["PYTHON_VLC_LIB_PATH"] = str(library)
    os.environ["VLC_PLUGIN_PATH"] = str(directory / "plugins")
    os.environ["PATH"] = str(directory) + os.pathsep + os.environ.get("PATH", "")
    add_dll_directory = getattr(os, "add_dll_directory", None)
    if callable(add_dll_directory):
        return add_dll_directory(str(directory))
    return None


def _load_vlc_module(vlc_dir, *, windows=None, importer=None):
    """Import LibVLC only after registering the installed directory with Windows."""
    dll_cookie = _configure_vlc_runtime(vlc_dir, windows=windows)
    loader = importer or importlib.import_module
    try:
        return loader("vlc"), dll_cookie
    except Exception:
        if dll_cookie is not None:
            dll_cookie.close()
        raise


def _channel_categories(channel):
    values = channel.get("categories") or []
    if not values and channel.get("group"):
        values = [channel["group"]]
    return [str(value).strip() for value in values if str(value).strip()]


def _channel_identity(channel):
    channel_id = str(channel.get("tvg_id") or "").split("@", 1)[0].strip().casefold()
    if channel_id:
        return "id:" + channel_id
    name = unicodedata.normalize("NFKC", str(channel.get("name") or "")).casefold().strip()
    if name.endswith(")"):
        base, separator, suffix = name.rpartition("(")
        suffix = suffix[:-1].strip()
        quality_suffix = (
            suffix in {"sd", "hd", "fhd", "uhd"}
            or (suffix[:-1].isdigit() and suffix[-1:] in {"p", "i"})
        )
        if separator and quality_suffix:
            name = base.strip()
    name = "".join(char for char in name if char.isalnum())
    if name:
        return "name:" + name
    return "url:" + stream_url_identity(str(channel.get("url") or ""))


def unique_channel_records(channels):
    """Collapse alternate stream URLs for the same channel identity."""
    result = []
    seen = set()
    for channel in channels:
        identity = _channel_identity(channel)
        if not identity or identity in seen:
            continue
        seen.add(identity)
        result.append(channel)
    return result


def enrich_authorized_russian_channels(channels, public_russian_catalog):
    """Attach RU metadata to operator-authorized streams only by exact tvg-id."""
    metadata_by_id = {}
    for record in public_russian_catalog:
        channel_id = str(record.get("tvg_id") or "").split("@", 1)[0].strip().casefold()
        if channel_id:
            metadata_by_id.setdefault(channel_id, record)

    enriched = []
    for channel in channels:
        item = dict(channel)
        raw_id = str(item.get("tvg_id") or "").split("@", 1)[0].strip().casefold()
        metadata = metadata_by_id.get(raw_id) if raw_id else None
        country = str(item.get("country") or "").strip().upper()
        language = str(item.get("language") or "").strip().casefold()
        explicitly_russian = (
            country in {"RU", "RUS", "RUSSIA"}
            or language in {"ru", "rus", "russian", "русский"}
        )
        if metadata is not None and not country:
            item["country"] = str(metadata.get("country") or "RU")
            if not item.get("categories") and metadata.get("categories"):
                item["categories"] = list(metadata["categories"])
            if item.get("group") in (None, "", "Без категории") and metadata.get("group"):
                item["group"] = metadata["group"]
            explicitly_russian = True
        if country and country not in {"RU", "RUS", "RUSSIA"} and not (
            language in {"ru", "rus", "russian", "русский"}
        ):
            continue
        if explicitly_russian:
            enriched.append(item)
    return unique_channel_records(enriched)


def _valid_png_snapshot(path):
    """Decode the snapshot instead of trusting an extension, signature or file size."""
    try:
        from PySide6.QtGui import QImage
        image = QImage(str(path))
        return not image.isNull() and image.width() > 0 and image.height() > 0
    except (OSError, RuntimeError, TypeError, ValueError):
        return False


def _pause_resume_confirmed(records):
    return any(
        item.get("pause_confirmed") and item.get("resume_confirmed")
        for item in records
    )


def _sustained_playback_confirmed(duration_seconds, requested_seconds=5.0):
    """Reject short/ended streams; the acceptance floor is always five seconds."""
    try:
        duration = float(duration_seconds)
        required = max(5.0, float(requested_seconds))
    except (TypeError, ValueError):
        return False
    return duration >= required


def select_test_channels(channels, limit=20):
    """Choose distinct supported network channels while spreading picks across categories."""
    candidates = []
    seen_urls = set()
    seen_channels = set()
    for channel in channels:
        url = str(channel.get("url") or "").strip()
        identity = _channel_identity(channel)
        url_key = stream_url_identity(url)
        if (
            urlparse(url).scheme.casefold() not in ALLOWED_STREAM_SCHEMES
            or url_key in seen_urls
            or identity in seen_channels
        ):
            continue
        seen_urls.add(url_key)
        seen_channels.add(identity)
        candidates.append(channel)
    categories = sorted({
        category for channel in candidates for category in _channel_categories(channel)
    }, key=str.casefold)
    selected = []
    selected_urls = set()
    # First pass aims to cover five distinct categories.
    for category in categories:
        channel = next(
            (item for item in candidates
             if category in _channel_categories(item)
             and stream_url_identity(str(item.get("url") or "")) not in selected_urls),
            None,
        )
        if channel is not None:
            selected.append(channel)
            selected_urls.add(stream_url_identity(str(channel.get("url") or "")))
        if len(selected) >= min(limit, 5):
            break
    # Second pass fills the sample without repeating stream URLs.
    for channel in candidates:
        if len(selected) >= limit:
            break
        url = stream_url_identity(str(channel.get("url") or ""))
        if url not in selected_urls:
            selected.append(channel)
            selected_urls.add(url)
    return selected, categories


def _rms(np, chunks):
    if not chunks:
        return 0.0
    values = np.concatenate([np.asarray(item) for item in chunks], axis=0)
    return float(np.sqrt(np.mean(np.square(values, dtype=np.float64))))


def probe_channel(channel, vlc_dir, app, widget, test_pause_resume=False, seconds=5.0):
    """Require LibVLC Playing, an actual video snapshot and non-silent WASAPI loopback."""
    dll_cookie = None
    instance = None
    player = None
    snapshot_path = ""
    result = {
        "channel": str(channel.get("name") or "")[:160],
        "stream_host": urlparse(str(channel.get("url") or "")).hostname or "",
        "category": _channel_categories(channel),
        "libvlc_playing": False,
        "playing_duration_seconds": 0.0,
        "playback_duration_confirmed": False,
        "video_output": False,
        "video_frame_confirmed": False,
        "audio_loopback_detected": False,
        "pause_confirmed": False,
        "resume_confirmed": False,
    }
    try:
        import numpy as np
        import soundcard as sc
        # python-vlc loads libvlc.dll during import; configure the installed
        # runtime and retain the DLL search cookie before that import happens.
        vlc, dll_cookie = _load_vlc_module(vlc_dir)

        speaker = sc.default_speaker()
        if speaker is None:
            raise RuntimeError("No default Windows audio output device")
        loopback = sc.get_microphone(speaker.id, include_loopback=True)
        if loopback is None:
            raise RuntimeError("WASAPI loopback is unavailable")
        result["audio_device"] = str(getattr(speaker, "name", speaker.id))

        widget.show()
        widget.raise_()
        app.processEvents()
        hwnd = int(widget.winId())
        instance = vlc.Instance("--quiet", "--no-video-title-show", "--network-caching=1500")
        player = instance.media_player_new()
        player.set_hwnd(hwnd)
        player.audio_set_mute(False)
        player.audio_set_volume(100)
        media = instance.media_new_location(str(channel["url"]))
        media.add_option(":network-caching=1500")
        player.set_media(media)

        with loopback.recorder(samplerate=48000, channels=2, blocksize=2048) as recorder:
            baseline = [recorder.record(numframes=4096) for _ in range(3)]
            if player.play() == -1:
                raise RuntimeError("LibVLC play() returned -1")
            started = time.monotonic()
            state = player.get_state()
            while time.monotonic() - started < 18:
                app.processEvents()
                if state in (vlc.State.Playing, vlc.State.Error, vlc.State.Ended):
                    break
                recorder.record(numframes=2048)
                time.sleep(0.1)
                state = player.get_state()
            result["libvlc_state"] = str(state)
            result["libvlc_playing"] = state == vlc.State.Playing
            if not result["libvlc_playing"]:
                result["reason"] = "LibVLC did not reach Playing"
                return result

            # Require a continuous Playing interval, not a transient startup state.
            # The audio capture itself supplies regular sampling while the duration
            # timer is running; a stream that ends early cannot pass this gate.
            minimum_playback_seconds = max(5.0, float(seconds))
            playing_started = time.monotonic()
            chunks = []
            while time.monotonic() - playing_started < minimum_playback_seconds:
                app.processEvents()
                if player.get_state() != vlc.State.Playing:
                    break
                chunks.append(recorder.record(numframes=8192))
            result["playing_duration_seconds"] = round(time.monotonic() - playing_started, 2)
            result["playback_duration_confirmed"] = (
                _sustained_playback_confirmed(
                    result["playing_duration_seconds"], minimum_playback_seconds
                )
                and player.get_state() == vlc.State.Playing
            )
            if not result["playback_duration_confirmed"]:
                result["reason"] = (
                    "LibVLC playback ended before the required continuous "
                    f"{minimum_playback_seconds:.1f} seconds"
                )
            baseline_rms = _rms(np, baseline)
            signal_rms = _rms(np, chunks)
            peak = max(
                (float(np.max(np.abs(np.asarray(item)))) for item in chunks),
                default=0.0,
            )
            signal_floor = max(0.0001, baseline_rms * 2.0)
            result["baseline_rms"] = round(baseline_rms, 8)
            result["audio_rms"] = round(signal_rms, 8)
            result["audio_peak"] = round(peak, 8)
            result["audio_loopback_detected"] = bool(
                signal_rms >= signal_floor and peak >= 0.001
            )

            try:
                result["video_output"] = bool(player.has_vout())
                width, height = player.video_get_size(0)
                result["video_size"] = [int(width), int(height)]
                if result["video_output"] and int(width) > 0 and int(height) > 0:
                    fd, snapshot_path = tempfile.mkstemp(prefix="krai_iptv_", suffix=".png")
                    os.close(fd)
                    os.unlink(snapshot_path)
                    snapshot_result = player.video_take_snapshot(0, snapshot_path, 0, 0)
                    snapshot_deadline = time.monotonic() + 1.0
                    while snapshot_result == 0 and time.monotonic() < snapshot_deadline and not os.path.isfile(snapshot_path):
                        app.processEvents()
                        time.sleep(0.1)
                    result["video_frame_confirmed"] = bool(
                        snapshot_result == 0 and _valid_png_snapshot(snapshot_path)
                    )
            except Exception as exc:
                result["video_probe_error"] = f"{type(exc).__name__}: {exc}"

            if test_pause_resume:
                player.set_pause(1)
                pause_deadline = time.monotonic() + 4
                while time.monotonic() < pause_deadline:
                    app.processEvents()
                    if player.get_state() == vlc.State.Paused:
                        result["pause_confirmed"] = True
                        break
                    recorder.record(numframes=2048)
                player.set_pause(0)
                resume_deadline = time.monotonic() + 5
                while time.monotonic() < resume_deadline:
                    app.processEvents()
                    if player.get_state() == vlc.State.Playing:
                        result["resume_confirmed"] = True
                        break
                    recorder.record(numframes=2048)

        result["verified"] = bool(
            result["libvlc_playing"]
            and result["playback_duration_confirmed"]
            and result["video_frame_confirmed"]
            and result["audio_loopback_detected"]
        )
        return result
    except Exception as exc:
        result["reason"] = f"{type(exc).__name__}: {exc}"
        return result
    finally:
        if snapshot_path and os.path.exists(snapshot_path):
            try:
                os.unlink(snapshot_path)
            except OSError:
                pass
        try:
            if player is not None:
                player.stop()
                player.release()
            if instance is not None:
                instance.release()
        except Exception:
            pass
        if dll_cookie is not None:
            dll_cookie.close()
        app.processEvents()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--authorized-playlist", default=os.environ.get("KRAI_IPTV_AUTHORIZED_PLAYLIST_URL", ""))
    parser.add_argument("--epg-url", default=os.environ.get("KRAI_IPTV_EPG_URL", ""))
    parser.add_argument("--output", default="iptv-live-audit.jsonl")
    parser.add_argument("--vlc-dir", default="")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--seconds", type=float, default=5.0)
    args = parser.parse_args()
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    public_catalog = []
    catalog_error = ""
    try:
        public_catalog = load_russian_catalog()
    except Exception as exc:
        catalog_error = f"{type(exc).__name__}: {exc}"

    authorized_channels = []
    playlist_error = ""
    if args.authorized_playlist:
        try:
            if args.authorized_playlist.startswith(("https://", "http://")):
                authorized_channels = [item.as_dict() for item in load_m3u_url(args.authorized_playlist)]
            else:
                authorized_channels = [item.as_dict() for item in load_m3u_file(args.authorized_playlist)]
        except Exception as exc:
            playlist_error = f"{type(exc).__name__}: {exc}"

    russian_channels = enrich_authorized_russian_channels(
        authorized_channels, public_catalog
    )
    public_russian_channels = unique_channel_records(public_catalog)
    selected, categories = select_test_channels(russian_channels, max(1, min(args.limit, 20)))
    epg_result = {"configured": bool(args.epg_url), "channels": 0, "programmes": 0, "matched_channels": 0}
    if args.epg_url:
        try:
            epg_channels, programmes = load_xmltv_url(args.epg_url)
            matched_ids = {
                match_xmltv_channel_id(item, epg_channels)
                for item in authorized_channels
            } - {""}
            epg_result.update({
                "channels": len(epg_channels),
                "programmes": len(programmes),
                "matched_channels": len(matched_ids),
                "matched_xmltv_ids": sorted(matched_ids),
            })
        except Exception as exc:
            epg_result["error"] = f"{type(exc).__name__}: {exc}"

    records = []
    if selected:
        try:
            from PySide6.QtCore import Qt
            from PySide6.QtWidgets import QApplication, QWidget
            os.environ["QT_QPA_PLATFORM"] = "windows" if os.name == "nt" else "offscreen"
            app = QApplication.instance() or QApplication([])
            widget = QWidget()
            widget.setAttribute(Qt.WA_NativeWindow, True)
            widget.resize(960, 540)
            widget.setWindowTitle("KRAI IPTV Live Audit")
            widget.show()
            app.processEvents()
            pause_resume_tested = False
            for channel in selected:
                result = probe_channel(
                    channel, args.vlc_dir, app, widget,
                    test_pause_resume=False,
                    seconds=args.seconds,
                )
                if result.get("verified") and not pause_resume_tested:
                    # A failed first candidate must not prevent a later working
                    # channel from being used for the real pause/resume check.
                    pause_result = probe_channel(
                        channel, args.vlc_dir, app, widget,
                        test_pause_resume=True,
                        seconds=args.seconds,
                    )
                    result["pause_confirmed"] = bool(pause_result.get("pause_confirmed"))
                    result["resume_confirmed"] = bool(pause_result.get("resume_confirmed"))
                    if pause_result.get("reason"):
                        result["pause_resume_reason"] = pause_result["reason"]
                    pause_resume_tested = True
                records.append(result)
        except Exception as exc:
            records.append({"verified": False, "reason": f"Audit environment: {type(exc).__name__}: {exc}"})

    verified = [item for item in records if item.get("verified")]
    verified_categories = {
        category for item in verified for category in item.get("category", [])
    }
    summary = {
        "public_russian_catalog_entries": len(public_catalog),
        "public_russian_catalog_unique_channels": len(public_russian_channels),
        "public_russian_catalog_categories": sorted({
            category for item in public_catalog for category in item.get("categories", [])
        }),
        "public_catalog_error": catalog_error,
        "authorized_playlist_configured": bool(args.authorized_playlist),
        "authorized_playlist_error": playlist_error,
        "authorized_playlist_entries": len(authorized_channels),
        "authorized_russian_channels": len(russian_channels),
        "authorized_playlist_categories": categories,
        "selected_streams": len(selected),
        "verified_video_and_audio_channels": len(verified),
        "verified_categories": sorted(verified_categories),
        "epg": epg_result,
        "acceptance_gates": {
            "at_least_20_russian_channels_found": max(
                len(public_russian_channels), len(russian_channels)
            ) >= 20,
            "at_least_10_distinct_authorized_channels_with_decoded_video_and_loopback_audio": len(verified) >= 10,
            "at_least_5_categories_with_verified_channels": len(verified_categories) >= 5,
            "epg_has_channel_matches": epg_result["matched_channels"] > 0,
            "pause_and_resume_confirmed": _pause_resume_confirmed(records),
            "human_audible_confirmation": "manual Windows 11 listening test required",
        },
        "verified_channels": [
            {
                "name": item.get("channel", ""),
                "stream_host": item.get("stream_host", ""),
                "categories": item.get("category", []),
                "playing_duration_seconds": item.get("playing_duration_seconds", 0.0),
                "video_frame_confirmed": item.get("video_frame_confirmed", False),
                "audio_loopback_detected": item.get("audio_loopback_detected", False),
            }
            for item in verified
        ],
        "pause_resume_tested_channels": [
            item.get("channel", "") for item in records
            if item.get("pause_confirmed") and item.get("resume_confirmed")
        ],
        "legal_note": "The public iptv-org list is discovery metadata only. Live tests require an explicitly supplied authorized playlist; no DRM, login, paywall or geo restriction is bypassed.",
    }
    required_gates = (
        "at_least_20_russian_channels_found",
        "at_least_10_distinct_authorized_channels_with_decoded_video_and_loopback_audio",
        "at_least_5_categories_with_verified_channels",
        "pause_and_resume_confirmed",
    )
    failed_gates = [name for name in required_gates if not summary["acceptance_gates"][name]]
    if args.epg_url and not summary["acceptance_gates"]["epg_has_channel_matches"]:
        failed_gates.append("epg_has_channel_matches")
    if not args.authorized_playlist:
        summary["acceptance_status"] = "skipped_no_authorized_playlist"
        summary["failed_gates"] = []
    elif failed_gates:
        summary["acceptance_status"] = "failed"
        summary["failed_gates"] = failed_gates
    elif not args.epg_url:
        summary["acceptance_status"] = "partial_epg_source_not_configured"
        summary["failed_gates"] = []
    else:
        summary["acceptance_status"] = "automated_gates_passed_manual_audible_check_pending"
        summary["failed_gates"] = []
    with output.open("w", encoding="utf-8") as stream:
        emit(stream, type="environment", platform=sys.platform, python=sys.version.split()[0])
        for record in records:
            emit(stream, type="channel", **record)
        emit(stream, type="summary", **summary)
    print(f"IPTV live audit written to {output}")
    if summary["acceptance_status"] == "failed":
        print("IPTV live acceptance failed: " + ", ".join(failed_gates), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
