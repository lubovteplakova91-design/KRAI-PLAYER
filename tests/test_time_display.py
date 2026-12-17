from krai_player.ui.widgets import format_track_position


def test_elapsed_and_remaining_time_formatting():
    assert format_track_position(30_000, 90_000, False) == "00:30"
    assert format_track_position(30_000, 90_000, True) == "−01:00"


def test_remaining_time_clamps_at_zero_and_handles_unknown_duration():
    assert format_track_position(120_000, 90_000, True) == "−00:00"
    assert format_track_position(12_000, 0, True) == "−00:00"
    assert format_track_position(12_000, 0, False) == "00:12"
