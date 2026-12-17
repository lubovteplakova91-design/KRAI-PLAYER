import base64
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest

from krai_player.core import metadata


PNG = b"\x89PNG\r\n\x1a\n" + b"krai-cover-image"


def flac_picture_block(image: bytes, mime: str = "image/png") -> bytes:
    mime_bytes = mime.encode("ascii")
    description = b"KRAI test cover"
    return b"".join((
        struct.pack(">I", 3),
        struct.pack(">I", len(mime_bytes)), mime_bytes,
        struct.pack(">I", len(description)), description,
        struct.pack(">IIII", 600, 600, 24, 0),
        struct.pack(">I", len(image)), image,
    ))


def assert_saved_cover(monkeypatch, tmp_path, media, expected: bytes, extension: str):
    monkeypatch.setattr(metadata, "get_app_data_dir", lambda: tmp_path)
    path = metadata._extract_embedded_art(media, str(tmp_path / "source.ogg"))
    assert path
    assert Path(path).suffix == extension
    assert Path(path).read_bytes() == expected


@pytest.mark.parametrize(
    ("extension", "tag_name"),
    [
        (".ogg", "metadata_block_picture"),
        (".opus", "METADATA_BLOCK_PICTURE"),
    ],
)
def test_ogg_and_opus_extract_vorbis_metadata_block_picture(
    monkeypatch, tmp_path, extension, tag_name
):
    encoded = base64.b64encode(flac_picture_block(PNG)).decode("ascii")
    media = SimpleNamespace(tags={tag_name: [encoded]}, pictures=[])

    assert_saved_cover(monkeypatch, tmp_path, media, PNG, ".png")


def test_vorbis_extracts_legacy_coverart_comment(monkeypatch, tmp_path):
    encoded = base64.b64encode(PNG).decode("ascii")
    media = SimpleNamespace(
        tags={"COVERART": [encoded], "COVERARTMIME": ["image/png"]},
        pictures=[],
    )

    assert_saved_cover(monkeypatch, tmp_path, media, PNG, ".png")


class FakeAsfByteArray:
    def __init__(self, payload):
        self.value = payload


def test_wma_extracts_asf_wm_picture_attribute(monkeypatch, tmp_path):
    payload = (
        b"\x03"
        + struct.pack("<I", len(PNG))
        + "image/png".encode("utf-16-le") + b"\x00\x00"
        + "KRAI test cover".encode("utf-16-le") + b"\x00\x00"
        + PNG
    )
    media = SimpleNamespace(
        tags={"WM/Picture": [FakeAsfByteArray(payload)]},
        pictures=[],
    )

    assert_saved_cover(monkeypatch, tmp_path, media, PNG, ".png")


def test_malformed_vorbis_picture_comment_is_ignored(tmp_path):
    media = SimpleNamespace(
        tags={"METADATA_BLOCK_PICTURE": ["not-base64!"]},
        pictures=[],
    )
    assert metadata._extract_embedded_art(media, str(tmp_path / "broken.opus")) == ""


def test_existing_flac_picture_object_extraction_is_preserved(
    monkeypatch, tmp_path
):
    media = SimpleNamespace(
        tags={},
        pictures=[SimpleNamespace(data=PNG, mime="image/png")],
    )

    assert_saved_cover(monkeypatch, tmp_path, media, PNG, ".png")


def test_mp3_extracts_id3_apic_frame(monkeypatch, tmp_path):
    frame = SimpleNamespace(data=PNG, mime="image/png")
    media = SimpleNamespace(tags={"APIC:": frame}, pictures=[])
    assert_saved_cover(monkeypatch, tmp_path, media, PNG, ".png")


def test_mp4_and_m4a_extract_covr_cover(monkeypatch, tmp_path):
    media = SimpleNamespace(tags={"covr": [PNG]}, pictures=[])
    assert_saved_cover(monkeypatch, tmp_path, media, PNG, ".png")


@pytest.mark.parametrize(
    "filename",
    [
        "cover.jpg",
        "folder.jpg",
        "front.jpg",
        "album.jpg",
        "track.jpg",
    ],
)
def test_audio_sidecar_lookup_finds_every_supported_cover_name(
    tmp_path, filename
):
    from pathlib import Path

    music_file = tmp_path / "track.mp3"
    music_file.write_bytes(b"not-decoded-by-this-test")
    expected = tmp_path / filename
    expected.write_bytes(PNG)

    found = metadata._find_sidecar_image(music_file, "audio")

    assert found == str(expected)


def test_track_named_sidecar_has_priority_over_generic_album_cover(tmp_path):
    music_file = tmp_path / "track.mp3"
    music_file.write_bytes(b"test")
    track_cover = tmp_path / "track.jpg"
    track_cover.write_bytes(PNG)
    (tmp_path / "cover.jpg").write_bytes(b"generic cover")

    assert metadata._find_sidecar_image(music_file, "audio") == str(track_cover)


def test_audio_sidecar_lookup_returns_empty_when_no_cover_exists(tmp_path):
    music_file = tmp_path / "track.mp3"
    music_file.write_bytes(b"test")
    assert metadata._find_sidecar_image(music_file, "audio") == ""
