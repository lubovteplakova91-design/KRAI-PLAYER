import os
import base64
import hashlib
import struct
from pathlib import Path
from PySide6.QtCore import QThread, Signal
from .database import get_app_data_dir

VIDEO_EXTENSIONS = {
    ".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv", ".flv", ".m4v", ".ts", ".mpg", ".mpeg", ".3gp"
}
AUDIO_EXTENSIONS = {
    ".mp3", ".flac", ".wav", ".aac", ".ogg", ".m4a", ".wma", ".opus", ".alac", ".aiff"
}
SUBTITLE_EXTENSIONS = {".srt", ".ass", ".ssa", ".sub", ".vtt"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def classify_file(file_path: str) -> str | None:
    ext = Path(file_path).suffix.lower()
    if ext in VIDEO_EXTENSIONS:
        return "video"
    if ext in AUDIO_EXTENSIONS:
        return "audio"
    return None


def extract_metadata(file_path: str) -> dict:
    p = Path(file_path)
    media_type = classify_file(file_path) or "audio"
    title = p.stem
    artist = "Неизвестный исполнитель"
    album = "Без альбома"
    duration_ms = 0
    resolution = ""
    codec = p.suffix.lstrip(".").upper()
    bitrate = 0
    try:
        file_stat = p.stat()
        file_size = file_stat.st_size
        modified_at_ns = file_stat.st_mtime_ns
    except OSError:
        file_size = 0
        modified_at_ns = 0
    poster_path = ""

    # Look for sidecar poster/cover image in the same folder
    poster_path = _find_sidecar_image(p, media_type)

    # Extract rich audio/video tags via mutagen if available
    try:
        import mutagen
        mf = mutagen.File(file_path, easy=False)
        if mf is not None:
            if getattr(mf, "info", None):
                length = getattr(mf.info, "length", 0)
                if length:
                    duration_ms = int(length * 1000)
                br = getattr(mf.info, "bitrate", 0)
                if br:
                    bitrate = int(br // 1000)
                w = getattr(mf.info, "width", 0)
                h = getattr(mf.info, "height", 0)
                if w and h:
                    resolution = f"{w}x{h}"

            # Extract text tags across ID3, MP4, Vorbis/FLAC
            tags = getattr(mf, "tags", None)
            if tags:
                t_val = _get_tag(tags, ["TIT2", "©nam", "title", "TITLE"])
                a_val = _get_tag(tags, ["TPE1", "©ART", "artist", "ARTIST"])
                al_val = _get_tag(tags, ["TALB", "©alb", "album", "ALBUM"])
                if t_val:
                    title = t_val
                if a_val:
                    artist = a_val
                if al_val:
                    album = al_val

                # Extract embedded album cover art if no sidecar image
                if not poster_path:
                    extracted = _extract_embedded_art(mf, file_path)
                    if extracted:
                        poster_path = extracted
    except Exception:
        pass

    return {
        "file_path": str(p),
        "media_type": media_type,
        "title": title,
        "artist": artist,
        "album": album,
        "duration_ms": duration_ms,
        "resolution": resolution,
        "codec": codec,
        "bitrate": bitrate,
        "file_size": file_size,
        "modified_at_ns": modified_at_ns,
        "poster_path": poster_path,
    }


def _get_tag(tags, keys: list[str]) -> str:
    for k in keys:
        if k in tags:
            val = tags[k]
            if hasattr(val, "text") and val.text:
                return str(val.text[0]).strip()
            if isinstance(val, (list, tuple)) and val:
                return str(val[0]).strip()
            return str(val).strip()
    return ""


def _find_sidecar_image(media_path: Path, media_type: str) -> str:
    parent = media_path.parent
    stem = media_path.stem
    candidates = [f"{stem}{ext}" for ext in IMAGE_EXTENSIONS]
    if media_type == "audio":
        candidates.extend([f"{name}{ext}" for name in ("cover", "folder", "front", "album") for ext in IMAGE_EXTENSIONS])
    else:
        candidates.extend([f"{stem}-poster{ext}" for ext in IMAGE_EXTENSIONS])
        candidates.extend([f"poster{ext}" for ext in IMAGE_EXTENSIONS])

    for cand in candidates:
        full = parent / cand
        if full.is_file():
            return str(full)
    return ""


def _picture_values(tags, keys: tuple[str, ...]):
    """Yield picture tag values without assuming a Mutagen tag container type."""
    for key in keys:
        try:
            value = tags.get(key)
        except AttributeError:
            value = tags[key] if key in tags else None
        if value is None:
            continue
        if isinstance(value, (list, tuple)):
            yield from value
        else:
            yield value


def _tag_payload(value) -> bytes:
    """Return bytes from Mutagen ASF attributes or ordinary bytes-like values."""
    raw = getattr(value, "value", value)
    if isinstance(raw, memoryview):
        return raw.tobytes()
    if isinstance(raw, bytes):
        return raw
    try:
        return bytes(raw)
    except (TypeError, ValueError):
        return b""


def _decode_base64_tag(value) -> bytes:
    raw = value if isinstance(value, bytes) else str(value or "").encode("ascii", errors="ignore")
    raw = b"".join(raw.split())
    if not raw:
        return b""
    try:
        return base64.b64decode(raw, validate=True)
    except (ValueError, base64.binascii.Error):
        return b""


def _parse_flac_picture_block(payload: bytes) -> tuple[bytes, str]:
    """Decode a FLAC picture block embedded as a Vorbis comment's base64 value."""
    try:
        offset = 0

        def read_u32() -> int:
            nonlocal offset
            if offset + 4 > len(payload):
                raise ValueError("truncated FLAC picture block")
            result = struct.unpack_from(">I", payload, offset)[0]
            offset += 4
            return result

        read_u32()  # picture type
        mime_length = read_u32()
        if mime_length > len(payload) - offset:
            raise ValueError("invalid FLAC picture MIME length")
        mime = payload[offset:offset + mime_length].decode("ascii", errors="replace")
        offset += mime_length

        description_length = read_u32()
        if description_length > len(payload) - offset:
            raise ValueError("invalid FLAC picture description length")
        offset += description_length

        # Width, height, colour depth and indexed-colour count.
        if offset + 16 > len(payload):
            raise ValueError("truncated FLAC picture dimensions")
        offset += 16
        image_length = read_u32()
        if image_length <= 0 or image_length > len(payload) - offset:
            raise ValueError("invalid FLAC picture data length")
        return payload[offset:offset + image_length], mime
    except (ValueError, struct.error):
        return b"", ""


def _parse_asf_picture(payload: bytes) -> tuple[bytes, str]:
    """Decode the ASF WM/Picture byte-array structure."""
    if len(payload) < 6:
        return b"", ""
    image_length = int.from_bytes(payload[1:5], "little", signed=False)
    if image_length <= 0:
        return b"", ""

    offset = 5

    def read_utf16le_zstring(position: int) -> tuple[str, int] | None:
        end = position
        # ASF WM/Picture stores both MIME type and description as
        # null-terminated UTF-16LE strings, so terminators are two bytes.
        while end + 1 < len(payload) and payload[end:end + 2] != b"\0\0":
            end += 2
        if end + 1 >= len(payload):
            return None
        value = payload[position:end].decode("utf-16-le", errors="replace")
        return value, end + 2

    mime_value = read_utf16le_zstring(offset)
    if mime_value is None:
        return b"", ""
    mime, offset = mime_value

    description_value = read_utf16le_zstring(offset)
    if description_value is None:
        return b"", ""
    _description, offset = description_value

    image = payload[offset:offset + image_length]
    if len(image) != image_length:
        return b"", ""
    return image, mime


def _image_extension(art_bytes: bytes, mime: str = "") -> str:
    mime = str(mime or "").lower()
    if "png" in mime or art_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if "webp" in mime or (len(art_bytes) >= 12 and art_bytes[:4] == b"RIFF" and art_bytes[8:12] == b"WEBP"):
        return ".webp"
    if "bmp" in mime or art_bytes.startswith(b"BM"):
        return ".bmp"
    if "gif" in mime or art_bytes.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    return ".jpg"


def _extract_embedded_art(mf, file_path: str) -> str:
    art_bytes = None
    mime = ""
    tags = getattr(mf, "tags", None)
    if tags:
        # ID3 APIC frames (MP3)
        for key in list(tags.keys()):
            if str(key).startswith("APIC"):
                frame = tags[key]
                art_bytes = getattr(frame, "data", None)
                mime = getattr(frame, "mime", "")
                break

        # MP4/M4A covr atom
        if art_bytes is None and "covr" in tags:
            covers = tags["covr"]
            if covers:
                art_bytes = bytes(covers[0])

        # Ogg Vorbis and Opus commonly store FLAC picture blocks as
        # base64-encoded METADATA_BLOCK_PICTURE comments.
        if art_bytes is None:
            for value in _picture_values(
                tags, ("metadata_block_picture", "METADATA_BLOCK_PICTURE")
            ):
                block = _decode_base64_tag(value)
                if block:
                    art_bytes, mime = _parse_flac_picture_block(block)
                    if art_bytes:
                        break

        # Legacy Vorbis comments may carry the raw image in COVERART.
        if art_bytes is None:
            mime_values = list(_picture_values(tags, ("coverartmime", "COVERARTMIME")))
            cover_mime = str(mime_values[0]) if mime_values else ""
            for value in _picture_values(tags, ("coverart", "COVERART")):
                art_bytes = _decode_base64_tag(value)
                if art_bytes:
                    mime = cover_mime
                    break

        # WMA/ASF stores one or more binary ASF picture structures in WM/Picture.
        if art_bytes is None:
            for value in _picture_values(tags, ("WM/Picture", "wm/picture")):
                art_bytes, mime = _parse_asf_picture(_tag_payload(value))
                if art_bytes:
                    break

    # FLAC files expose decoded picture objects through mf.pictures.
    if art_bytes is None and getattr(mf, "pictures", None):
        for pic in mf.pictures:
            art_bytes = getattr(pic, "data", None)
            mime = getattr(pic, "mime", "")
            if art_bytes:
                break

    if art_bytes:
        art_bytes = bytes(art_bytes)
        ext = _image_extension(art_bytes, mime)
        digest = hashlib.sha256(file_path.encode("utf-8", errors="ignore")).hexdigest()[:20]
        out_path = get_app_data_dir() / "covers" / f"{digest}{ext}"
        if not out_path.exists():
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(art_bytes)
        return str(out_path)
    return ""


class LibraryScannerWorker(QThread):
    progress = Signal(int, str)
    batch_scanned = Signal(list)
    finished_scan = Signal(int)

    def __init__(
        self,
        paths: list[str],
        parent=None,
        known_cache: dict[str, tuple[int, int]] | None = None,
    ):
        super().__init__(parent)
        self.paths = paths
        self.known_cache = known_cache or {}
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        files_to_scan: list[str] = []
        seen: set[str] = set()

        def add_if_changed(file_path: str):
            try:
                stat = os.stat(file_path)
            except OSError:
                return
            key = os.path.normcase(os.path.abspath(file_path))
            if key in seen:
                return
            seen.add(key)
            cached = self.known_cache.get(key)
            current = (int(stat.st_size), int(stat.st_mtime_ns))
            if cached == current:
                return
            files_to_scan.append(file_path)

        for path in self.paths:
            if not os.path.exists(path):
                continue
            if os.path.isfile(path):
                if classify_file(path):
                    add_if_changed(path)
            elif os.path.isdir(path):
                for root, _, filenames in os.walk(path):
                    if self._cancelled:
                        self.finished_scan.emit(0)
                        return
                    for filename in filenames:
                        full_path = os.path.join(root, filename)
                        if classify_file(full_path):
                            add_if_changed(full_path)

        total = len(files_to_scan)
        count = 0
        batch: list[dict] = []
        for index, file_path in enumerate(files_to_scan, start=1):
            if self._cancelled:
                break
            try:
                batch.append(extract_metadata(file_path))
                count += 1
            except OSError:
                continue

            if len(batch) >= 50:
                self.batch_scanned.emit(batch)
                batch = []

            if index % 20 == 0 or index == total:
                percent = int((index / max(1, total)) * 100)
                self.progress.emit(percent, os.path.basename(file_path))

        if batch:
            self.batch_scanned.emit(batch)
        self.finished_scan.emit(count)
