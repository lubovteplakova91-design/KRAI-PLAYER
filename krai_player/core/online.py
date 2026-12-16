"""Legal-license-filtered Internet Archive streaming search for KRAI PLAYER."""

import json
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from PySide6.QtCore import QThread, Signal


# Only licenses that permit redistribution/remixing with attribution, or
# public-domain/CC0 works, are exposed in the in-app search results.
ALLOWED_LICENSES = {
    "http://creativecommons.org/publicdomain/mark/1.0/",
    "https://creativecommons.org/publicdomain/zero/1.0/",
    "http://creativecommons.org/publicdomain/zero/1.0/",
    "https://creativecommons.org/licenses/by/2.0/",
    "http://creativecommons.org/licenses/by/2.0/",
    "https://creativecommons.org/licenses/by/3.0/",
    "http://creativecommons.org/licenses/by/3.0/",
    "https://creativecommons.org/licenses/by/4.0/",
    "http://creativecommons.org/licenses/by/4.0/",
    "https://creativecommons.org/licenses/by-sa/2.0/",
    "http://creativecommons.org/licenses/by-sa/2.0/",
    "https://creativecommons.org/licenses/by-sa/3.0/",
    "http://creativecommons.org/licenses/by-sa/3.0/",
    "https://creativecommons.org/licenses/by-sa/4.0/",
    "http://creativecommons.org/licenses/by-sa/4.0/",
}

AUDIO_SUFFIXES = (".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".wav")


def _get_json(url: str, timeout: int = 12):
    request = Request(url, headers={"User-Agent": "KRAI-PLAYER/1.0 (online audio search)"})
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8", errors="replace"))


class InternetArchiveSearchWorker(QThread):
    """Search public/CC-licensed audio metadata; media bytes are streamed by LibVLC."""

    results_ready = Signal(list)
    error_occurred = Signal(str)

    def __init__(self, query: str, limit: int = 12, parent=None):
        super().__init__(parent)
        self.query = str(query or "").strip()
        self.limit = max(1, min(20, int(limit)))

    def run(self):
        if not self.query:
            self.results_ready.emit([])
            return
        try:
            safe_query = self.query.replace('"', " ").replace("\\", " ").strip()
            search_query = f'mediatype:audio AND (title:"{safe_query}" OR creator:"{safe_query}")'
            params = [
                ("q", search_query),
                ("fl[]", "identifier"),
                ("fl[]", "title"),
                ("fl[]", "creator"),
                ("fl[]", "year"),
                ("rows", str(max(30, self.limit * 3))),
                ("page", "1"),
                ("output", "json"),
            ]
            search_url = "https://archive.org/advancedsearch.php?" + urlencode(params)
            search_data = _get_json(search_url)
            docs = search_data.get("response", {}).get("docs", [])
            results = []
            for doc in docs:
                if self.isInterruptionRequested() or len(results) >= self.limit:
                    break
                identifier = str(doc.get("identifier") or "").strip()
                if not identifier:
                    continue
                try:
                    metadata = _get_json(f"https://archive.org/metadata/{quote(identifier, safe='')}")
                    item_meta = metadata.get("metadata", {}) or {}
                    license_url = str(item_meta.get("licenseurl") or "").strip().rstrip("/") + "/"
                    if license_url not in ALLOWED_LICENSES:
                        continue
                    files = metadata.get("files", []) or []
                    audio_file = None
                    for item in files:
                        name = str(item.get("name") or "")
                        suffix = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
                        fmt = str(item.get("format") or "").lower()
                        if suffix in AUDIO_SUFFIXES and not item.get("private"):
                            if any(token in fmt for token in ("mp3", "flac", "ogg", "aac", "wave", "m4a", "opus")) or suffix in AUDIO_SUFFIXES:
                                audio_file = item
                                break
                    if not audio_file:
                        continue
                    filename = str(audio_file.get("name") or "")
                    if not filename:
                        continue
                    stream_url = f"https://archive.org/download/{quote(identifier, safe='')}/{quote(filename, safe='/')}"
                    duration_value = item_meta.get("runtime") or audio_file.get("length") or 0
                    try:
                        duration_ms = int(float(duration_value) * 1000)
                    except (TypeError, ValueError):
                        duration_ms = 0
                    title = str(item_meta.get("title") or doc.get("title") or identifier)
                    creator = item_meta.get("creator") or doc.get("creator") or "Неизвестный исполнитель"
                    if isinstance(creator, list):
                        creator = ", ".join(str(value) for value in creator[:3])
                    results.append({
                        "file_path": stream_url,
                        "media_type": "audio",
                        "title": title,
                        "artist": str(creator),
                        "album": str(item_meta.get("collection") or "Internet Archive"),
                        "duration_ms": duration_ms,
                        "source": "Internet Archive",
                        "license_url": license_url,
                        "identifier": identifier,
                        "is_online": True,
                    })
                except Exception:
                    # One malformed or unavailable archive item must not abort search.
                    continue
            self.results_ready.emit(results)
        except Exception as exc:
            self.error_occurred.emit(f"Поиск Internet Archive не удался: {exc}")
