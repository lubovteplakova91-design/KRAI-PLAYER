import os
import base64
import hashlib
from pathlib import Path
from PySide6.QtCore import QThread, Signal
from .database import get_app_data_dir

VIDEO_EXTENSIONS = {
    ".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv", ".flv", ".m4v", ".ts", ".mpg", ".mpeg", ".3gp"
}
AUDIO_EXTENSIONS = {
    ".mp3", ".flac", ".wav", ".aac", ".ogg", ".m4a", ".wma", ".opus", ".alac", ".aiff",
    ".ape", ".wv", ".mid", ".midi", ".mod", ".xm", ".it"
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

    # Embedded artwork takes precedence over folder sidecars. The UI uses
    # the KRAI logo only when neither source produced a valid cover path.
    if not poster_path:
        poster_path = _find_sidecar_image(p, media_type)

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


def _extract_embedded_art(mf, file_path: str) -> str:
    art_bytes = None
    ext = ".jpg"
    tags = getattr(mf, "tags", None)
    if tags:
        # ID3 APIC frames (MP3)
        for key in list(tags.keys()):
            if str(key).startswith("APIC"):
                frame = tags[key]
                art_bytes = getattr(frame, "data", None)
                mime = getattr(frame, "mime", "")
                if "png" in mime.lower():
                    ext = ".png"
                break
        # MP4/M4A covr atom
        if art_bytes is None and "covr" in tags:
            covers = tags["covr"]
            if covers:
                art_bytes = bytes(covers[0])
                if art_bytes.startswith(b"\x89PNG"):
                    ext = ".png"

    # FLAC and Ogg/Vorbis/Opus pictures. Vorbis comments store the
    # FLAC picture block as base64 in METADATA_BLOCK_PICTURE.
    if art_bytes is None and hasattr(mf, "pictures") and mf.pictures:
        pic = mf.pictures[0]
        art_bytes = pic.data
        if "png" in getattr(pic, "mime", "").lower():
            ext = ".png"

    if art_bytes is None and tags:
        encoded_pictures = tags.get("metadata_block_picture", [])
        if isinstance(encoded_pictures, (str, bytes)):
            encoded_pictures = [encoded_pictures]
        for encoded in encoded_pictures:
            try:
                from mutagen.flac import Picture
                raw = base64.b64decode(encoded)
                picture = Picture(raw)
                art_bytes = picture.data
                if "png" in (picture.mime or "").lower():
                    ext = ".png"
                if art_bytes:
                    break
            except Exception:
                continue

    # Windows Media/ASF stores WM/Picture as type + byte length + UTF-16
    # MIME/description strings + raw image data.
    if art_bytes is None and tags:
        try:
            pictures = tags.get("WM/Picture", [])
            if not isinstance(pictures, (list, tuple)):
                pictures = [pictures]
            for picture in pictures:
                raw = bytes(picture)
                if len(raw) < 6:
                    continue
                data_length = int.from_bytes(raw[1:5], "little")
                offset = 5
                for _ in range(2):
                    end = offset
                    while end + 1 < len(raw) and raw[end:end + 2] != b"\\x00\\x00":
                        end += 2
                    offset = min(len(raw), end + 2)
                candidate = raw[offset:offset + data_length]
                if candidate:
                    art_bytes = candidate
                    if candidate.startswith(b"\\x89PNG"):
                        ext = ".png"
                    break
        except Exception:
            pass

    # APEv2 cover art stores a filename, NUL, then the image bytes.
    if art_bytes is None and tags:
        for key in ("Cover Art (Front)", "Cover Art (Back)"):
            try:
                value = tags.get(key)
                raw = bytes(value) if value is not None else b""
                if b"\x00" in raw:
                    art_bytes = raw.split(b"\x00", 1)[1]
                    if art_bytes.startswith(b"\x89PNG"):
                        ext = ".png"
                    break
            except Exception:
                continue

    if art_bytes:
        digest = hashlib.sha256(file_path.encode("utf-8", errors="ignore")).hexdigest()[:20]
        out_path = get_app_data_dir() / "covers" / f"{digest}{ext}"
        if not out_path.exists():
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
