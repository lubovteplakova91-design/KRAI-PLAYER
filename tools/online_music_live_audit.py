"""Opt-in live diagnostics for all registered Online Music catalog providers.

Performs real API searches, tiny HTTP Range probes and real LibVLC playback.
The Windows audio check captures PCM from the default speaker loopback while
exercising pause, resume and next-track switching. No track is saved to disk.
Loopback PCM is technical output evidence, not proof that a person listened.
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import ssl
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

# Running a script by path puts tools/ first on sys.path; add the repository root
# so the diagnostic can import the same production package as the application.
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from krai_player.core import online_music
from krai_player.core.online_credentials import OnlineCredentialStore
from krai_player.core.online_music import JamendoProvider, create_online_providers


QUERIES = (
    "Bohemian Rhapsody",  # song title
    "Queen",              # artist
    "ambient",            # genre / mood catalogue
    "jazz",               # genre catalogue
    "Кино",               # Russian query
    "Nirvana",            # English artist
)


def emit(stream, **record):
    stream.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    stream.flush()


def install_request_trace(stream, query_context):
    """Trace API/redirect status and payload counts without secrets or response bodies."""
    original = online_music.urlopen
    original_json = online_music._json_request

    def traced_json(url, headers=None, data=None, timeout=12, retries=0):
        payload = original_json(
            url, headers=headers, data=data, timeout=timeout, retries=retries
        )
        parts = urlsplit(url)
        raw_count = None
        stream_fields = []
        records = []
        if parts.path.endswith("/advancedsearch.php"):
            records = payload.get("response", {}).get("docs", [])
            raw_count = len(records)
        elif "/metadata/" in parts.path:
            raw_count = len(payload.get("files", []))
            metadata = payload.get("metadata", {})
            records = [metadata] if isinstance(metadata, dict) else []
        elif parts.path.endswith("/tracks/search"):
            records = payload.get("data", [])
            raw_count = len(records)
        elif parts.path.endswith("/recording/"):
            records = payload.get("recordings", [])
            raw_count = len(records)
        elif parts.hostname == "ws.audioscrobbler.com":
            records = (
                payload.get("results", {}).get("trackmatches", {}).get("track", [])
                if isinstance(payload, dict) else []
            )
            if isinstance(records, dict):
                records = [records]
            raw_count = len(records)
        elif parts.hostname == "itunes.apple.com" and parts.path.endswith("/search"):
            records = payload.get("results", []) if isinstance(payload, dict) else []
            raw_count = len(records)
        elif parts.path.rstrip("/").endswith("/tracks"):
            records = payload if isinstance(payload, list) else payload.get("results", [])
            raw_count = len(records)
        elif parts.path.endswith("/streams") and isinstance(payload, dict):
            stream_fields = sorted(key for key, value in payload.items()
                                   if key.endswith("_url") and value)
        license_values = sorted({
            str(item.get("license") or item.get("license_ccurl") or item.get("licenseurl") or "").strip()
            for item in records
            if isinstance(item, dict)
            and (item.get("license") or item.get("license_ccurl") or item.get("licenseurl"))
        })
        emit(
            stream,
            type="provider_payload",
            query=query_context.get("query", ""),
            host=parts.hostname or "",
            path=parts.path,
            raw_count=raw_count,
            raw_license_values=license_values[:20],
            stream_fields=stream_fields,
            filters=query_context.get("filters", {}),
        )
        return payload

    online_music._json_request = traced_json

    def traced(request, timeout=12):
        raw_url = request.full_url if hasattr(request, "full_url") else str(request)
        parts = urlsplit(raw_url)
        started = time.monotonic()
        base = {
            "type": "provider_http",
            "host": parts.hostname or "",
            "path": parts.path,
        }
        try:
            response = original(request, timeout=timeout)
            final = urlsplit(response.geturl())
            emit(
                stream,
                **base,
                http_status=int(response.status),
                final_host=final.hostname or "",
                elapsed_ms=round((time.monotonic() - started) * 1000),
            )
            return response
        except HTTPError as exc:
            emit(stream, **base, http_status=exc.code,
                 elapsed_ms=round((time.monotonic() - started) * 1000))
            raise
        except (URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, socket.gaierror):
                category = "dns"
            elif isinstance(reason, ssl.SSLError) or isinstance(exc, ssl.SSLError):
                category = "tls"
            elif isinstance(exc, TimeoutError):
                category = "timeout"
            else:
                category = "network"
            emit(
                stream,
                **base,
                error_category=category,
                error_type=type(exc).__name__,
                error=str(reason),
                elapsed_ms=round((time.monotonic() - started) * 1000),
            )
            raise

    online_music.urlopen = traced


def probe_stream(url: str) -> dict:
    """Check that an HTTPS media URL responds without downloading the track."""
    if not url.startswith("https://"):
        return {"status": "rejected_non_https"}
    request = Request(
        url,
        headers={
            "User-Agent": "KRAI-PLAYER-live-audit/1.0",
            "Range": "bytes=0-1",
        },
    )
    started = time.monotonic()
    try:
        with urlopen(request, timeout=15) as response:
            sample = response.read(2)
            return {
                "http_status": int(response.status),
                "content_type": response.headers.get("Content-Type", ""),
                "range_supported": response.status == 206,
                "sample_bytes": len(sample),
                "final_host": urlsplit(response.geturl()).hostname or "",
                "elapsed_ms": round((time.monotonic() - started) * 1000),
            }
    except HTTPError as exc:
        return {"http_status": exc.code, "error": f"HTTP {exc.code}"}
    except (URLError, TimeoutError, OSError) as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


def probe_libvlc(url: str, vlc_dir: str | None) -> dict:
    """Try opening/decoding a stream with LibVLC's dummy audio output."""
    dll_cookie = None
    if vlc_dir and os.name == "nt":
        vlc_dir = str(Path(vlc_dir).resolve())
        if not Path(vlc_dir, "libvlc.dll").is_file():
            return {"state": "not_run", "reason": "libvlc.dll not found"}
        dll_cookie = os.add_dll_directory(vlc_dir)
        os.environ["PATH"] = vlc_dir + os.pathsep + os.environ.get("PATH", "")
        os.environ["VLC_PLUGIN_PATH"] = str(Path(vlc_dir, "plugins"))
    try:
        try:
            import vlc
        except Exception as exc:
            return {"state": "not_run", "reason": f"python-vlc unavailable: {exc}"}
        instance = vlc.Instance("--aout=dummy", "--no-video", "--quiet")
        if instance is None:
            return {"state": "error", "reason": "LibVLC instance creation failed"}
        player = instance.media_player_new()
        media = instance.media_new_location(url)
        player.set_media(media)
        started = time.monotonic()
        if player.play() == -1:
            player.release()
            instance.release()
            return {"state": "error", "reason": "LibVLC play() returned -1"}
        state = player.get_state()
        while time.monotonic() - started < 12:
            if state in (vlc.State.Playing, vlc.State.Error, vlc.State.Ended):
                break
            time.sleep(0.2)
            state = player.get_state()
        result = {
            "state": str(state),
            "reached_playing": state == vlc.State.Playing,
            "elapsed_ms": round((time.monotonic() - started) * 1000),
            "note": "dummy audio output; this does not prove audible sound",
        }
        player.stop()
        player.release()
        instance.release()
        return result
    except Exception as exc:
        return {"state": "error", "reason": f"{type(exc).__name__}: {exc}"}
    finally:
        if dll_cookie is not None:
            dll_cookie.close()


def probe_libvlc_audio_output(
    url: str,
    vlc_dir: str | None,
    seconds: float = 4.0,
    next_url: str = "",
) -> dict:
    """Capture real PCM from the default Windows output and exercise pause/resume/next."""
    dll_cookie = None
    player = None
    instance = None
    try:
        try:
            import numpy as np
            import soundcard as sc
            import vlc
        except Exception as exc:
            return {"verified": False, "reason": f"audio diagnostic dependency unavailable: {exc}"}

        speaker = sc.default_speaker()
        if speaker is None:
            return {"verified": False, "reason": "Windows has no default audio output device"}
        loopback = sc.get_microphone(speaker.id, include_loopback=True)

        if vlc_dir and os.name == "nt":
            vlc_dir = str(Path(vlc_dir).resolve())
            if not Path(vlc_dir, "libvlc.dll").is_file():
                return {"verified": False, "reason": "libvlc.dll not found"}
            dll_cookie = os.add_dll_directory(vlc_dir)
            os.environ["PATH"] = vlc_dir + os.pathsep + os.environ.get("PATH", "")
            os.environ["VLC_PLUGIN_PATH"] = str(Path(vlc_dir, "plugins"))

        instance = vlc.Instance("--no-video", "--quiet")
        if instance is None:
            return {"verified": False, "reason": "LibVLC instance creation failed"}
        player = instance.media_player_new()
        player.audio_set_mute(False)
        player.audio_set_volume(100)
        player.set_media(instance.media_new_location(url))

        def rms_of(chunks):
            if not chunks:
                return 0.0
            samples = np.concatenate([np.asarray(x) for x in chunks], axis=0)
            return float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))

        def wait_for(target_state, recorder, timeout=6.0):
            deadline = time.monotonic() + timeout
            state = player.get_state()
            while time.monotonic() < deadline:
                if state == target_state:
                    return state
                recorder.record(numframes=4096)
                state = player.get_state()
            return state

        with loopback.recorder(samplerate=48000, blocksize=2048) as recorder:
            baseline_chunks = [recorder.record(numframes=4096) for _ in range(5)]
            started = time.monotonic()
            if player.play() == -1:
                return {"verified": False, "reason": "LibVLC play() returned -1"}
            playing_state = wait_for(vlc.State.Playing, recorder, timeout=12.0)
            initial_playing_confirmed = playing_state == vlc.State.Playing
            initial_chunks = []
            initial_deadline = time.monotonic() + max(1.0, float(seconds) / 3.0)
            while time.monotonic() < initial_deadline and playing_state == vlc.State.Playing:
                initial_chunks.append(recorder.record(numframes=8192))
                playing_state = player.get_state()
            initial_rms = rms_of(initial_chunks)

            # Exercise the actual LibVLC pause and resume controls while
            # continuously observing the Windows speaker loopback.
            player.set_pause(1)
            paused_state = wait_for(vlc.State.Paused, recorder, timeout=4.0)
            paused_chunks = [recorder.record(numframes=4096) for _ in range(3)]
            paused_rms = rms_of(paused_chunks)
            player.set_pause(0)
            resumed_state = wait_for(vlc.State.Playing, recorder, timeout=6.0)
            resume_confirmed = resumed_state == vlc.State.Playing
            resumed_chunks = []
            resumed_deadline = time.monotonic() + 1.5
            while time.monotonic() < resumed_deadline and resumed_state == vlc.State.Playing:
                resumed_chunks.append(recorder.record(numframes=8192))
                resumed_state = player.get_state()
            resumed_rms = rms_of(resumed_chunks)

            switch_state = "not_tested"
            switch_playing_confirmed = False
            switch_rms = 0.0
            if next_url.startswith("https://"):
                player.set_media(instance.media_new_location(next_url))
                if player.play() != -1:
                    switch_state = wait_for(vlc.State.Playing, recorder, timeout=12.0)
                    switch_playing_confirmed = switch_state == vlc.State.Playing
                    switched_chunks = []
                    switch_deadline = time.monotonic() + 1.5
                    while time.monotonic() < switch_deadline and switch_state == vlc.State.Playing:
                        switched_chunks.append(recorder.record(numframes=8192))
                        switch_state = player.get_state()
                    switch_rms = rms_of(switched_chunks)

        baseline = rms_of(baseline_chunks)
        signal_floor = max(0.0001, baseline * 2.0)
        peak = max(
            (float(np.max(np.abs(np.asarray(x)))) for x in initial_chunks + resumed_chunks),
            default=0.0,
        )
        initial_audible = (
            initial_playing_confirmed
            and initial_rms >= signal_floor
            and peak >= 0.001
        )
        resumed_audible = (
            resume_confirmed and resumed_rms >= signal_floor
        )
        switch_verified = (
            switch_playing_confirmed and switch_rms >= signal_floor
            if next_url.startswith("https://") else False
        )
        verified = (
            initial_audible
            and paused_state == vlc.State.Paused
            and resumed_audible
        )

        return {
            "verified": bool(verified),
            "pause_confirmed": paused_state == vlc.State.Paused,
            "resume_confirmed": resumed_state == vlc.State.Playing and resumed_audible,
            "switch_confirmed": bool(switch_verified),
            "audio_device": str(getattr(speaker, "name", speaker.id)),
            "initial_libvlc_state": str(playing_state),
            "initial_playing_confirmed": bool(initial_playing_confirmed),
            "paused_libvlc_state": str(paused_state),
            "resumed_libvlc_state": str(resumed_state),
            "resume_confirmed": bool(resume_confirmed),
            "switch_libvlc_state": str(switch_state),
            "switch_playing_confirmed": bool(switch_playing_confirmed),
            "signal_floor": round(signal_floor, 8),
            "baseline_rms": round(baseline, 8),
            "initial_rms": round(initial_rms, 8),
            "paused_rms": round(paused_rms, 8),
            "resumed_rms": round(resumed_rms, 8),
            "switch_rms": round(switch_rms, 8),
            "peak": round(peak, 8),
            "elapsed_ms": round((time.monotonic() - started) * 1000),
            "note": "non-silent PCM captured from the default Windows speaker loopback; not a human listening test",
        }
    except Exception as exc:
        return {"verified": False, "reason": f"{type(exc).__name__}: {exc}"}
    finally:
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


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="online-music-live-audit.jsonl")
    parser.add_argument("--vlc-dir", default="")
    args = parser.parse_args()
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        credentials = OnlineCredentialStore().load()
    except Exception:
        credentials = {}
    providers = create_online_providers(credentials)
    jamendo_test_client_id_used = False
    if not (credentials.get("jamendo_client_id") or os.environ.get("KRAI_JAMENDO_CLIENT_ID")):
        # Jamendo explicitly publishes this read-only client ID for API testing.
        # It is used only by this diagnostic script, never by the installed app.
        providers["Jamendo"] = JamendoProvider(client_id="709fa152")
        jamendo_test_client_id_used = True
    tested_libvlc = set()
    playback_attempts = {}
    attempted_playback_tracks = set()
    audio_output_verified = {}
    catalogue_tracks = {}
    filtered_searches = []
    playback_sources = {"Audius", "Jamendo", "Internet Archive", "Wikimedia Commons"}
    with output.open("w", encoding="utf-8") as stream:
        query_context = {"query": ""}
        install_request_trace(stream, query_context)
        emit(
            stream,
            type="environment",
            platform=sys.platform,
            python=sys.version.split()[0],
            configured_credentials={
                "Jamendo": bool(credentials.get("jamendo_client_id") or os.environ.get("KRAI_JAMENDO_CLIENT_ID")),
                "Last.fm": bool(credentials.get("lastfm_api_key") or os.environ.get("KRAI_LASTFM_API_KEY")),
                "Audius": bool(credentials.get("audius_api_key") or os.environ.get("KRAI_AUDIUS_API_KEY")),
                "Jamendo_official_test_client_id_used": jamendo_test_client_id_used,
                "SoundCloud": bool(
                    os.environ.get("KRAI_SOUNDCLOUD_CLIENT_ID")
                    and os.environ.get("KRAI_SOUNDCLOUD_CLIENT_SECRET")
                ),
                "SoundCloud_aggregation_approved": (
                    os.environ.get("KRAI_SOUNDCLOUD_AGGREGATION_APPROVED", "").strip().lower()
                    in {"1", "true", "yes"}
                ),
                "SoundCloud_credentials": bool(
                    credentials.get("soundcloud_client_id")
                    and credentials.get("soundcloud_client_secret")
                    or (
                        os.environ.get("KRAI_SOUNDCLOUD_CLIENT_ID")
                        and os.environ.get("KRAI_SOUNDCLOUD_CLIENT_SECRET")
                    )
                ),
            },
            queries=list(QUERIES),
            structured_filters=[
                {"genre": "Rock"},
                {"genre": "Electronic"},
                {"mood": "Спокойная"},
                {"mood": "Энергичная"},
            ],
        )
        for query in QUERIES:
            query_context["query"] = query
            query_context["filters"] = {}
            for name, provider in providers.items():
                if (
                    name == "SoundCloud"
                    and os.environ.get("KRAI_SOUNDCLOUD_AGGREGATION_APPROVED", "").strip().lower()
                    not in {"1", "true", "yes"}
                ):
                    emit(
                        stream,
                        type="provider_skipped",
                        provider=name,
                        query=query,
                        reason="requires separate written approval for multi-source on-demand aggregation",
                    )
                    continue
                started = time.monotonic()
                try:
                    tracks = provider.search(query, limit=5)
                    for found_track in tracks:
                        found_id = str(found_track.track_id or "").strip()
                        identity = (
                            name,
                            found_id or (
                                str(found_track.artist or "").casefold(),
                                str(found_track.title or "").casefold(),
                            ),
                        )
                        catalogue_tracks.setdefault(identity, {
                            "provider": name,
                            "track_id": found_id,
                            "title": found_track.title,
                            "artist": found_track.artist,
                            "source_url": found_track.source_url,
                            "license_url": found_track.license_url,
                        })
                    emit(
                        stream,
                        type="search",
                        provider=name,
                        query=query,
                        result_count=len(tracks),
                        elapsed_ms=round((time.monotonic() - started) * 1000),
                    )
                    stream_probe_done = False
                    for track_index, track in enumerate(tracks):
                        stream_url = str(track.stream_url or "")
                        next_track = (
                            tracks[track_index + 1]
                            if track_index + 1 < len(tracks) else None
                        )
                        next_stream_url = (
                            str(next_track.stream_url or "")
                            if next_track is not None
                            and str(next_track.track_id) != str(track.track_id)
                            else ""
                        )
                        stream_probe = (
                            probe_stream(stream_url)
                            if stream_url.startswith("https://") and not stream_probe_done
                            else {"status": "not_probed"}
                            if stream_url.startswith("https://")
                            else {"status": "metadata_only"}
                        )
                        if stream_url.startswith("https://"):
                            stream_probe_done = True
                        record = {
                            "type": "track",
                            "provider": name,
                            "query": query,
                            "track_id": track.track_id,
                            "title": track.title,
                            "artist": track.artist,
                            "album": track.album,
                            "duration_ms": track.duration_ms,
                            "artwork_available": bool(track.artwork_url),
                            "source_url": track.source_url,
                            "license_url": track.license_url,
                            "playback_status": (
                                "stream_url_resolved" if stream_url.startswith("https://")
                                else "metadata_only"
                            ),
                            "stream_host": urlsplit(stream_url).hostname or "",
                            "stream_probe": stream_probe,
                        }
                        if (
                            stream_url.startswith("https://")
                            and name not in tested_libvlc
                            and args.vlc_dir
                        ):
                            record["libvlc_dummy_diagnostic"] = probe_libvlc(
                                stream_url, args.vlc_dir
                            )
                            if record["libvlc_dummy_diagnostic"].get("reached_playing"):
                                tested_libvlc.add(name)
                        if stream_url.startswith("https://") and name in playback_sources:
                            attempt_key = (name, str(track.track_id))
                            attempts = playback_attempts.get(name, 0)
                            if (
                                attempt_key not in attempted_playback_tracks
                                and attempts < 5
                                and len(audio_output_verified) < 10
                            ):
                                attempted_playback_tracks.add(attempt_key)
                                playback_attempts[name] = attempts + 1
                                record["windows_audio_output"] = probe_libvlc_audio_output(
                                    stream_url, args.vlc_dir, seconds=4.0,
                                    next_url=next_stream_url,
                                )
                                if record["windows_audio_output"].get("verified"):
                                    # Count compositions, not repeated search
                                    # hits or the same recording from two APIs.
                                    unique_key = (
                                        " ".join(str(track.artist or "").casefold().split()),
                                        " ".join(str(track.title or "").casefold().split()),
                                    )
                                    verified = audio_output_verified.setdefault(
                                        unique_key,
                                        {
                                            "track_id": track.track_id,
                                            "title": track.title,
                                            "artist": track.artist,
                                            "source_url": track.source_url,
                                            "audio_device": record["windows_audio_output"].get("audio_device", ""),
                                            "providers": [],
                                            "pause_confirmed": False,
                                            "resume_confirmed": False,
                                            "switch_confirmed": False,
                                        },
                                    )
                                    if name not in verified["providers"]:
                                        verified["providers"].append(name)
                                    verified["pause_confirmed"] = (
                                        verified["pause_confirmed"]
                                        or bool(record["windows_audio_output"].get("pause_confirmed"))
                                    )
                                    verified["resume_confirmed"] = (
                                        verified["resume_confirmed"]
                                        or bool(record["windows_audio_output"].get("resume_confirmed"))
                                    )
                                    verified["switch_confirmed"] = (
                                        verified["switch_confirmed"]
                                        or bool(record["windows_audio_output"].get("switch_confirmed"))
                                    )
                        emit(stream, **record)
                except Exception as exc:
                    emit(
                        stream,
                        type="search_error",
                        provider=name,
                        query=query,
                        elapsed_ms=round((time.monotonic() - started) * 1000),
                        error=f"{type(exc).__name__}: {exc}",
                    )
        # Live tests of native genre/mood API filtering. These use the
        # exact adapters used by the desktop UI; no fixture/mock tracks.
        for name in ("Audius", "Jamendo"):
            provider = providers.get(name)
            if provider is None:
                continue
            for filters in (
                {"genre": "Rock"},
                {"genre": "Electronic"},
                {"mood": "Спокойная"},
                {"mood": "Энергичная"},
            ):
                query_context["query"] = ""
                query_context["filters"] = dict(filters)
                started = time.monotonic()
                try:
                    tracks = provider.search("", limit=10, filters=filters, offset=0)
                    filter_record = {
                        "provider": name,
                        "filters": dict(filters),
                        "result_count": len(tracks),
                    }
                    filtered_searches.append(filter_record)
                    for found_track in tracks:
                        found_id = str(found_track.track_id or "").strip()
                        identity = (
                            name,
                            found_id or (
                                str(found_track.artist or "").casefold(),
                                str(found_track.title or "").casefold(),
                            ),
                        )
                        catalogue_tracks.setdefault(identity, {
                            "provider": name,
                            "track_id": found_id,
                            "title": found_track.title,
                            "artist": found_track.artist,
                            "source_url": found_track.source_url,
                            "license_url": found_track.license_url,
                        })
                    emit(
                        stream,
                        type="filtered_search",
                        provider=name,
                        query="",
                        filters=filters,
                        result_count=len(tracks),
                        elapsed_ms=round((time.monotonic() - started) * 1000),
                    )
                    for track in tracks[:10]:
                        emit(
                            stream,
                            type="filtered_track",
                            provider=name,
                            filters=filters,
                            track_id=track.track_id,
                            title=track.title,
                            artist=track.artist,
                            duration_ms=track.duration_ms,
                            source_url=track.source_url,
                            license_url=track.license_url,
                            stream_url_resolved=bool(track.stream_url),
                        )
                except Exception as exc:
                    emit(
                        stream,
                        type="filtered_search_error",
                        provider=name,
                        filters=filters,
                        error=f"{type(exc).__name__}: {exc}",
                    )
        query_context["filters"] = {}
        verified_tracks = list(audio_output_verified.values())
        verified_providers = sorted({
            provider
            for item in verified_tracks
            for provider in item["providers"]
        })
        genre_searches = [
            item for item in filtered_searches
            if "genre" in item["filters"] and item["result_count"] > 0
        ]
        mood_searches = [
            item for item in filtered_searches
            if "mood" in item["filters"] and item["result_count"] > 0
        ]
        control_gates = {
            "pause_confirmed": any(item["pause_confirmed"] for item in verified_tracks),
            "resume_confirmed": any(item["resume_confirmed"] for item in verified_tracks),
            "next_track_switch_confirmed": any(item["switch_confirmed"] for item in verified_tracks),
        }
        acceptance_gates = {
            "ten_unique_real_catalogue_tracks": len(catalogue_tracks) >= 10,
            "five_tracks_with_non_silent_windows_pcm": len(audio_output_verified) >= 5,
            "at_least_two_playback_sources": len(verified_providers) >= 2,
            "genre_filter_returned_real_tracks": bool(genre_searches),
            "mood_filter_returned_real_tracks": bool(mood_searches),
            **control_gates,
            "human_listening_confirmation": "not available from CI loopback capture",
        }
        emit(
            stream,
            type="summary",
            libvlc_dummy_providers_tested=sorted(tested_libvlc),
            catalogue_unique_track_count=len(catalogue_tracks),
            catalogue_unique_tracks=list(catalogue_tracks.values()),
            windows_audio_output_verified_count=len(audio_output_verified),
            windows_audio_output_verified_providers=verified_providers,
            windows_audio_output_verified_tracks=verified_tracks,
            live_filtered_searches=filtered_searches,
            acceptance_gates=acceptance_gates,
        )
    print(f"Live Online Music audit written to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
