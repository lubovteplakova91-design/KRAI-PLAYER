"""Opt-in live diagnostics for all registered Online Music catalog providers.

Performs real API searches and tiny HTTP Range probes (at most 2 audio bytes).
It never downloads a track. Optional LibVLC checks use dummy audio output and
report decoder state, not audible playback.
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

    def traced_json(url, headers=None, data=None, timeout=12):
        payload = original_json(url, headers=headers, data=data, timeout=timeout)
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
        )
        for query in QUERIES:
            query_context["query"] = query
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
                    emit(
                        stream,
                        type="search",
                        provider=name,
                        query=query,
                        result_count=len(tracks),
                        elapsed_ms=round((time.monotonic() - started) * 1000),
                    )
                    stream_probe_done = False
                    for track in tracks:
                        stream_url = str(track.stream_url or "")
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
                            record["libvlc"] = probe_libvlc(stream_url, args.vlc_dir)
                            if record["libvlc"].get("reached_playing"):
                                tested_libvlc.add(name)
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
        emit(stream, type="summary", libvlc_providers_tested=sorted(tested_libvlc))
    print(f"Live Online Music audit written to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
