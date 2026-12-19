"""Live Radio Browser and LibVLC smoke audit for Windows CI.

This checks the public directory and asks LibVLC to decode a real radio stream.
The CI audio output is deliberately muted/dummy; it does not claim physical
speaker verification.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# Script execution puts tools/ first on sys.path; import the production package
# from the repository root exactly as the application does.
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _write(path: Path, record: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    parser.add_argument("--vlc-dir", default="")
    args = parser.parse_args()
    output = Path(args.output)
    if output.exists():
        output.unlink()
    now = datetime.now(timezone.utc).isoformat()
    record = {"checked_at": now, "provider": "Radio Browser"}
    try:
        from krai_player.core.radio_browser import RadioBrowserProvider
        provider = RadioBrowserProvider(timeout=12)
        stations = provider.search_stations(limit=10)
        record.update({
            "api_status": "ok",
            "stations_returned": len(stations),
            "sample_stations": [
                {"uuid": item.station_uuid, "name": item.name, "stream_url": item.stream_url}
                for item in stations[:5]
            ],
        })
    except Exception as exc:
        record.update({"api_status": "error", "error": str(exc)})
        _write(output, record)
        print(json.dumps(record, ensure_ascii=False))
        return 0

    dll_cookie = None
    instance = None
    player = None
    if args.vlc_dir:
        vlc_dir = Path(args.vlc_dir).resolve()
        if vlc_dir.is_dir() and (vlc_dir / "libvlc.dll").is_file():
            os.environ["PYTHON_VLC_MODULE_PATH"] = str(vlc_dir)
            os.environ["PYTHON_VLC_LIB_PATH"] = str(vlc_dir / "libvlc.dll")
            os.environ["VLC_PLUGIN_PATH"] = str(vlc_dir / "plugins")
            add_dll_directory = getattr(os, "add_dll_directory", None)
            if callable(add_dll_directory):
                dll_cookie = add_dll_directory(str(vlc_dir))
            os.environ["PATH"] = str(vlc_dir) + os.pathsep + os.environ.get("PATH", "")

    decoded = None
    try:
        # Import only after preparing the installed VLC directory and keeping
        # the AddDllDirectory handle alive for the lifetime of LibVLC.
        import vlc
        instance = vlc.Instance("--intf=dummy", "--no-video", "--quiet", "--aout=dummy")
        if instance is None:
            raise RuntimeError("LibVLC instance creation failed")
        player = instance.media_player_new()
        player.audio_set_mute(True)
        for station in stations:
            try:
                player.stop()
                player.set_media(instance.media_new(station.stream_url))
                result = player.play()
                if result == -1:
                    continue
                deadline = time.monotonic() + 12
                while time.monotonic() < deadline:
                    state = player.get_state()
                    if state == vlc.State.Playing:
                        decoded = {
                            "station_uuid": station.station_uuid,
                            "station_name": station.name,
                            "stream_url": station.stream_url,
                            "libvlc_state": str(state),
                            "audio_output": "dummy-muted",
                        }
                        break
                    if state in (vlc.State.Error, vlc.State.Ended, vlc.State.Stopped):
                        break
                    time.sleep(0.25)
                if decoded:
                    break
            except Exception:
                continue
    except Exception as exc:
        record["libvlc_error"] = str(exc)
    finally:
        if player is not None:
            try:
                player.stop()
                player.release()
            except Exception:
                pass
        if instance is not None:
            try:
                instance.release()
            except Exception:
                pass
        if dll_cookie is not None:
            dll_cookie.close()

    record["libvlc_stream_decode"] = "confirmed" if decoded else "not_confirmed"
    record["decoded_station"] = decoded
    record["physical_speaker_output"] = "not_tested_in_CI"
    _write(output, record)
    print(json.dumps(record, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
