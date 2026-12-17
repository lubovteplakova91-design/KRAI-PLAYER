import pytest

from krai_player.ui.main_window import _iptv_playback_duration_confirmed


@pytest.mark.parametrize(
    ("duration", "required", "expected"),
    [
        (0.0, 5.0, False),
        (1.2, 5.0, False),
        (4.99, 5.0, False),
        (5.0, 5.0, True),
        (8.5, 5.0, True),
        (8.5, 9.0, False),
        (4.0, 1.0, False),
        ("invalid", 5.0, False),
        (None, 5.0, False),
    ],
)
def test_iptv_ui_requires_minimum_continuous_playback_duration(
    duration, required, expected
):
    assert _iptv_playback_duration_confirmed(duration, required) is expected
