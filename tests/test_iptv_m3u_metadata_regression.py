import pytest

from krai_player.core import iptv
from krai_player.core.iptv import (
    IPTVLibrary, load_m3u_url, parse_m3u, stream_url_identity,
)
from tools import iptv_live_audit


def test_comma_inside_attribute_does_not_split_title():
    channels = parse_m3u(
        '#EXTM3U\n#EXTINF:-1 tvg-name="News, Local" group-title="News, Local",Actual title\n'
        'https://example.org/live/News.m3u8\n'
    )
    assert len(channels) == 1
    assert channels[0].name == "Actual title"
    assert channels[0].group == "News, Local"


def test_distinct_case_sensitive_paths_are_not_deduplicated():
    channels = parse_m3u(
        '#EXTM3U\n#EXTINF:-1,First\nhttps://example.org/Live.m3u8\n'
        '#EXTINF:-1,Second\nhttps://example.org/live.m3u8\n'
        '#EXTINF:-1,Duplicate\nhttps://example.org/Live.m3u8\n'
    )
    assert [c.name for c in channels] == ["First", "Second"]



def test_operator_supplied_signed_and_xtream_style_urls_are_not_discarded():
    channels = parse_m3u(
        '#EXTM3U\n'
        '#EXTINF:-1 tvg-id="news.example" tvg-name="News HD" group-title="Новости",'
        'Authorized News\n'
        'https://stream.example/live/operator/pass/42.ts?token=AbC123\n'
        '#EXTINF:-1 tvg-id="movies.example" tvg-name="Cinema",'
        'Authorized Cinema\n'
        'https://cdn.example/channel/index.m3u8?signature=QwErTy\n'
    )
    assert [item.name for item in channels] == ["Authorized News", "Authorized Cinema"]
    assert channels[0].tvg_name == "News HD"
    assert channels[0].tvg_id == "news.example"
    assert channels[0].group == "Новости"
    assert channels[0].url.endswith("/live/operator/pass/42.ts?token=AbC123")


def test_url_identity_folds_only_scheme_and_host_not_path_or_query():
    first = "HTTPS://MEDIA.EXAMPLE:443/Live/News.m3u8?Token=AbC"
    same_origin = "https://media.example/Live/News.m3u8?Token=AbC"
    different_path = "https://media.example/live/News.m3u8?Token=AbC"
    different_query = "https://media.example/Live/News.m3u8?token=AbC"
    assert stream_url_identity(first) == stream_url_identity(same_origin)
    assert stream_url_identity(first) != stream_url_identity(different_path)
    assert stream_url_identity(first) != stream_url_identity(different_query)


class _MemorySettingsDB:
    def __init__(self):
        self.values = {}

    def get_setting(self, key, default=""):
        return self.values.get(key, default)

    def set_setting(self, key, value):
        self.values[key] = str(value)


def test_iptv_library_allows_case_sensitive_source_paths_and_resets_attestation():
    library = IPTVLibrary(_MemorySettingsDB())
    upper = library.add_source("Upper", "https://lists.example/Live/list.m3u")
    lower = library.add_source("Lower", "https://lists.example/live/list.m3u")
    assert upper["id"] != lower["id"]

    library.replace_source_channels(
        upper, [{"name": "News", "url": "https://cdn.example/Live.m3u8"}]
    )
    library.update_source(upper["id"], rights_confirmed_by_user=True)
    library.replace_source_channels(
        upper, [{"name": "News Updated", "url": "https://cdn.example/live.m3u8"}]
    )
    saved_source = next(x for x in library.sources() if x["id"] == upper["id"])
    saved_channel = next(
        x for x in library.channels() if x.get("source_id") == upper["id"]
    )
    assert saved_source["rights_confirmed_by_user"] is False
    assert saved_channel["rights_confirmed_by_user"] is False


def test_network_m3u_falls_back_to_windows_1251(monkeypatch):
    payload = (
        "#EXTM3U\n#EXTINF:-1,Первый канал\n"
        "https://stream.example/live.m3u8\n"
    ).encode("cp1251")

    class FakeResponse:
        headers = {"Content-Encoding": ""}

        def __init__(self):
            self.offset = 0

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def geturl(self):
            return "https://list.example/playlist.m3u"

        def read(self, size=-1):
            if size < 0:
                size = len(payload) - self.offset
            chunk = payload[self.offset:self.offset + size]
            self.offset += len(chunk)
            return chunk

    monkeypatch.setattr(iptv, "urlopen", lambda *_args, **_kwargs: FakeResponse())
    channels = load_m3u_url("https://list.example/playlist.m3u")
    assert len(channels) == 1
    assert channels[0].name == "Первый канал"


def test_vlc_runtime_paths_are_registered_before_python_vlc_import(tmp_path, monkeypatch):
    runtime = tmp_path / "vlc"
    runtime.mkdir()
    (runtime / "libvlc.dll").write_bytes(b"test dll placeholder")
    (runtime / "plugins").mkdir()

    class Cookie:
        closed = False

        def close(self):
            self.closed = True

    cookie = Cookie()
    # _configure_vlc_runtime mutates process environment intentionally; arrange
    # for pytest to restore every variable after this isolated loader test.
    for key in ("PATH", "PYTHON_VLC_MODULE_PATH", "PYTHON_VLC_LIB_PATH", "VLC_PLUGIN_PATH"):
        monkeypatch.setenv(key, iptv_live_audit.os.environ.get(key, ""))
    monkeypatch.setattr(
        iptv_live_audit.os, "add_dll_directory",
        lambda directory: cookie, raising=False,
    )
    loaded = object()

    def importer(module_name):
        assert module_name == "vlc"
        assert iptv_live_audit.os.environ["PYTHON_VLC_MODULE_PATH"] == str(runtime.resolve())
        assert iptv_live_audit.os.environ["PYTHON_VLC_LIB_PATH"] == str(runtime.resolve() / "libvlc.dll")
        assert iptv_live_audit.os.environ["VLC_PLUGIN_PATH"] == str(runtime.resolve() / "plugins")
        assert str(runtime.resolve()) in iptv_live_audit.os.environ["PATH"].split(iptv_live_audit.os.pathsep)
        return loaded

    module, registered_cookie = iptv_live_audit._load_vlc_module(
        str(runtime), windows=True, importer=importer,
    )
    assert module is loaded
    assert registered_cookie is cookie
    assert cookie.closed is False
    registered_cookie.close()
    assert cookie.closed is True


def test_authorized_iptv_audit_channel_selector_accepts_supported_vlc_protocols():
    channels = [
        {"name": "Secure", "url": "https://secure.example/live.m3u8", "group": "News"},
        {"name": "HTTP", "url": "http://clear.example/live.m3u8", "group": "Sports"},
        {"name": "RTSP", "url": "rtsp://camera.example/live", "group": "Cameras"},
        {"name": "UDP", "url": "udp://239.1.1.1:1234", "group": "Multicast"},
        {"name": "Duplicate", "url": "http://clear.example/live.m3u8", "group": "Other"},
    ]
    selected, categories = iptv_live_audit.select_test_channels(channels)
    assert {item["name"] for item in selected} == {"Secure", "HTTP", "RTSP", "UDP"}
    assert {"News", "Sports", "Cameras", "Multicast"}.issubset(set(categories))



@pytest.mark.parametrize(
    "scheme",
    ["http", "https", "rtsp", "rtsps", "rtmp", "rtmps", "rtp", "udp", "mms", "mmsh", "mmsu", "srt"],
)
def test_m3u_parser_accepts_supported_libvlc_network_stream_schemes(scheme):
    channels = parse_m3u(
        f"#EXTM3U\n#EXTINF:-1,Channel\n{scheme}://media.example/live\n"
    )
    assert len(channels) == 1
    assert channels[0].url.startswith(f"{scheme}://")


@pytest.mark.parametrize(
    "url",
    [
        "file:///C:/Windows/win.ini",
        "smb://media.example/share/channel",
        "javascript://media.example/channel",
        "rtsp://user:password@media.example/live",
    ],
)
def test_m3u_parser_rejects_local_or_credentialed_unsupported_stream_urls(url):
    assert parse_m3u(f"#EXTM3U\n#EXTINF:-1,Channel\n{url}\n") == []


def test_vlc_stream_url_identity_keeps_case_sensitive_rtsp_paths():
    assert stream_url_identity("rtsp://MEDIA.EXAMPLE:554/Live") == "rtsp://media.example/Live"
    assert stream_url_identity("rtsp://media.example/Live") != stream_url_identity(
        "rtsp://media.example/live"
    )
