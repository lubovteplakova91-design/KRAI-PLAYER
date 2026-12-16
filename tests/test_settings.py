from krai_player.core.constants import DEFAULT_VOLUME, KEYBOARD_VOLUME_STEP
from krai_player.core.database import MediaDatabase


def test_new_library_uses_conservative_volume_default(tmp_path):
    db = MediaDatabase(str(tmp_path / "library.db"))
    try:
        assert DEFAULT_VOLUME == 50
        assert KEYBOARD_VOLUME_STEP == 2
        assert db.get_setting("volume") == "50"
        assert db.get_setting("time_display_mode") == "elapsed"
        assert db.get_setting("auto_next_episode") == "0"
    finally:
        db.conn.close()
