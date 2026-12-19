from krai_player.core.iptv import IPTVError, parse_m3u


def test_large_m3u_keeps_all_valid_channels_and_distinct_case_sensitive_urls():
    entries = ["#EXTM3U"]
    for index in range(2500):
        suffix = "A" if index % 2 == 0 else "a"
        entries.append(
            f'#EXTINF:-1 tvg-id="channel.{index}" group-title="Новости",Channel {index}'
        )
        entries.append(f"https://streams.example/live/Channel{index}{suffix}.m3u8")
    playlist = "\n".join(entries)

    channels = parse_m3u(playlist)

    assert len(channels) == 2500
    assert channels[0].name == "Channel 0"
    assert channels[-1].tvg_id == "channel.2499"
    assert channels[0].url != channels[1].url


def test_invalid_or_empty_m3u_fails_with_user_readable_error():
    import pytest

    with pytest.raises(IPTVError, match="Плейлист пуст"):
        parse_m3u("")
    with pytest.raises(IPTVError, match="отсутствует заголовок #EXTM3U"):
        parse_m3u("#EXTINF:-1,No header\nhttps://streams.example/live.m3u8")
