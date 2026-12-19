from urllib.request import Request, urlopen

from tools.iptv_local_stream_audit import (
    LocalIPTVHTTPFixture,
    build_mjpeg_pcm_avi,
    run_import_acceptance,
)


def test_controlled_local_http_m3u8_logo_xmltv_search_and_sqlite_roundtrip():
    media = build_mjpeg_pcm_avi()
    assert media[:4] == b"RIFF"
    assert media[8:12] == b"AVI "

    with LocalIPTVHTTPFixture(media) as server:
        result = run_import_acceptance(server)

    assert result["m3u8_loaded"] is True
    assert result["channel_count"] == 2
    assert result["metadata_preserved"] is True
    assert result["logo_downloaded"] is True
    assert result["logo_decoded"] is True
    assert result["xmltv_loaded"] is True
    assert result["epg_current_next_matched"] is True
    assert result["search_filter_confirmed"] is True
    assert result["sqlite_sources_favourites_history_persisted"] is True


def test_controlled_local_http_fixture_supports_libvlc_byte_ranges():
    media = build_mjpeg_pcm_avi()
    with LocalIPTVHTTPFixture(media) as server:
        request = Request(
            f"{server.base_url}/streams/channel-one.avi",
            headers={"Range": "bytes=0-63"},
        )
        with urlopen(request, timeout=5) as response:
            payload = response.read()
            assert response.status == 206
            assert response.headers["Content-Range"] == f"bytes 0-63/{len(media)}"
            assert len(payload) == 64
            assert payload[:12] == b"RIFF" + (len(media) - 8).to_bytes(4, "little") + b"AVI "


def test_controlled_local_http_playlist_serves_two_distinct_stream_urls():
    media = build_mjpeg_pcm_avi()
    with LocalIPTVHTTPFixture(media) as server:
        with urlopen(f"{server.base_url}/playlist.m3u8", timeout=5) as response:
            playlist = response.read().decode("utf-8")
        assert "tvg-id=\"local.news\"" in playlist
        assert "tvg-id=\"local.sports\"" in playlist
        assert "/streams/channel-one.avi" in playlist
        assert "/streams/channel-two.avi" in playlist
