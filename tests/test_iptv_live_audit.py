from tools.iptv_live_audit import select_test_channels


def test_select_test_channels_spreads_sample_across_categories_and_https_only():
    channels = [
        {"name": "News", "url": "https://a.example/live", "categories": ["Новости"]},
        {"name": "Movies", "url": "https://b.example/live", "categories": ["Кино"]},
        {"name": "Sports", "url": "https://c.example/live", "categories": ["Спорт"]},
        {"name": "Music", "url": "https://d.example/live", "categories": ["Музыка"]},
        {"name": "Kids", "url": "https://e.example/live", "categories": ["Детские"]},
        {"name": "Insecure", "url": "http://f.example/live", "categories": ["Новости"]},
        {"name": "Duplicate", "url": "https://a.example/live", "categories": ["Развлекательные"]},
    ]
    selected, categories = select_test_channels(channels, limit=5)
    assert len(selected) == 5
    assert len({item["url"] for item in selected}) == 5
    assert all(item["url"].startswith("https://") for item in selected)
    assert len({category for item in selected for category in item["categories"]}) >= 5
    assert len(categories) == 5


def test_select_test_channels_respects_limit_and_skips_empty_urls():
    channels = [
        {"name": "A", "url": "https://a.example/live", "group": "Новости"},
        {"name": "B", "url": "https://b.example/live", "group": "Кино"},
        {"name": "Empty", "url": "", "group": "Спорт"},
    ]
    selected, categories = select_test_channels(channels, limit=1)
    assert len(selected) == 1
    assert selected[0]["name"] == "B"
    assert categories == ["Кино", "Новости"]



def test_sustained_playback_gate_rejects_transient_playing_state():
    from tools.iptv_live_audit import _sustained_playback_confirmed

    assert not _sustained_playback_confirmed(0.9)
    assert not _sustained_playback_confirmed(4.99)
    assert _sustained_playback_confirmed(5.0)
    assert _sustained_playback_confirmed(6.5)
    assert not _sustained_playback_confirmed(6.5, requested_seconds=7)
    assert not _sustained_playback_confirmed("not-a-duration")



def test_select_test_channels_counts_unique_channel_ids_not_stream_variants():
    channels = [
        {
            "name": "Channel HD",
            "url": "https://a.example/1080.m3u8",
            "tvg_id": "channel.example@HD",
            "categories": ["Новости"],
        },
        {
            "name": "Channel SD",
            "url": "https://a.example/576.m3u8",
            "tvg_id": "channel.example@SD",
            "categories": ["Новости"],
        },
        {
            "name": "Other channel",
            "url": "https://b.example/live.m3u8",
            "tvg_id": "other.example",
            "categories": ["Кино"],
        },
    ]
    selected, categories = select_test_channels(channels, limit=20)
    assert {item["name"] for item in selected} == {"Channel HD", "Other channel"}
    assert len({item["tvg_id"].split("@", 1)[0] for item in selected}) == 2


def test_select_test_channels_deduplicates_names_with_quality_suffix_when_id_missing():
    channels = [
        {"name": "Первый канал (1080p)", "url": "https://a.example/1080.m3u8"},
        {"name": "Первый канал (720p)", "url": "https://a.example/720.m3u8"},
    ]
    selected, _categories = select_test_channels(channels, limit=20)
    assert len(selected) == 1



def test_authorized_stream_metadata_uses_exact_tvg_id_only_and_keeps_stream_url():
    from tools.iptv_live_audit import enrich_authorized_russian_channels

    authorized = [
        {"name": "Custom name", "url": "https://licensed.example/live", "tvg_id": "ru.news@HD"},
        {"name": "No ID match", "url": "https://licensed.example/other", "tvg_id": "unknown.id"},
        {"name": "Explicit foreign country", "url": "https://licensed.example/foreign", "tvg_id": "ru.news", "country": "US"},
    ]
    catalogue = [
        {"name": "RU News", "url": "https://public-catalog.example/not-for-playback", "tvg_id": "ru.news", "country": "RU", "categories": ["Новости"], "group": "Новости"},
    ]

    result = enrich_authorized_russian_channels(authorized, catalogue)
    assert len(result) == 1
    assert result[0]["name"] == "Custom name"
    assert result[0]["url"] == "https://licensed.example/live"
    assert result[0]["country"] == "RU"
    assert result[0]["categories"] == ["Новости"]


def test_authorized_russian_channels_can_be_selected_from_explicit_country_or_language():
    from tools.iptv_live_audit import enrich_authorized_russian_channels

    result = enrich_authorized_russian_channels(
        [
            {"name": "RU country", "url": "https://a.example/live", "country": "RU"},
            {"name": "RU language", "url": "https://b.example/live", "language": "rus"},
            {"name": "Unknown", "url": "https://c.example/live"},
        ],
        [],
    )
    assert [item["name"] for item in result] == ["RU country", "RU language"]


def test_live_audit_pause_resume_gate_accepts_any_verified_stream():
    from tools.iptv_live_audit import _pause_resume_confirmed

    records = [
        {"channel": "Offline", "pause_confirmed": False, "resume_confirmed": False},
        {"channel": "Working", "pause_confirmed": True, "resume_confirmed": True},
    ]
    assert _pause_resume_confirmed(records)
    assert not _pause_resume_confirmed(records[:1])


def test_live_audit_rejects_non_png_and_accepts_png_with_dimensions(tmp_path):
    import struct
    from tools.iptv_live_audit import _valid_png_snapshot

    invalid = tmp_path / "not-an-image.png"
    invalid.write_bytes(b"not a PNG")
    assert not _valid_png_snapshot(str(invalid))

    valid = tmp_path / "snapshot.png"
    header = (
        b"\\x89PNG\\r\\n\\x1a\\n"
        + struct.pack(">I", 13)
        + b"IHDR"
        + struct.pack(">II", 1920, 1080)
    )
    valid.write_bytes(header)
    assert _valid_png_snapshot(str(valid))

    zero_size = tmp_path / "zero.png"
    zero_size.write_bytes(
        b"\\x89PNG\\r\\n\\x1a\\n"
        + struct.pack(">I", 13)
        + b"IHDR"
        + struct.pack(">II", 0, 1080)
    )
    assert not _valid_png_snapshot(str(zero_size))
