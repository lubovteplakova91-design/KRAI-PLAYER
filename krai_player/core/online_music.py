"""Legal-aware online music search adapters.

Only tracks with a known, explicitly permitted licence/access status are returned
as playable. The module resolves stream URLs but never downloads audio files.
"""
from __future__ import annotations

import base64
import html
import json
import re
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
import os
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


class OnlineProviderError(RuntimeError):
    pass


@dataclass(frozen=True)
class OnlineTrack:
    provider: str
    track_id: str
    title: str
    artist: str
    duration_ms: int
    artwork_url: str
    stream_url: str
    source_url: str
    license_url: str
    attribution: str
    album: str = ""
    preview_url: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "track_id": self.track_id,
            "title": self.title,
            "artist": self.artist,
            "duration_ms": self.duration_ms,
            "artwork_url": self.artwork_url,
            "stream_url": self.stream_url,
            "source_url": self.source_url,
            "license_url": self.license_url,
            "attribution": self.attribution,
            "album": self.album,
            "preview_url": self.preview_url,
            "has_stream_url": _https_url(self.stream_url),
            "playback_status": (
                "stream_url_resolved" if _https_url(self.stream_url)
                else "metadata_only"
            ),
            "media_type": "audio",
            "is_online": True,
        }


# Provider-native discovery tags. UI labels remain readable while API values
# stay exact to each catalogue's documented vocabulary.
_AUDIUS_GENRES = {
    "Hip-Hop": "Hip-Hop/Rap", "Русский рэп": "Hip-Hop/Rap",
    "Trap": "Trap", "Dark Rap": "Hip-Hop/Rap",
    "Pop": "Pop", "Rock": "Rock", "Alternative": "Alternative",
    "Electronic": "Electronic", "Deep House": "Deep House",
    "Techno": "Techno", "Trance": "Trance",
    "Drum and Bass": "Drum & Bass", "Ambient": "Ambient",
    "Jazz": "Jazz", "Blues": "Blues", "Metal": "Metal",
    "Folk": "Folk", "Classical": "Classical", "Reggae": "Reggae",
    "R&B": "R&B/Soul", "Soul": "R&B/Soul", "Indie": "Alternative",
    "Lo-Fi": "Lo-Fi", "Soundtracks": "Soundtrack",
    "Авторская песня": "Folk", "Дворовая песня": "Folk",
}
_JAMENDO_GENRES = {
    "Русский шансон": "chanson", "Дворовая песня": "folk",
    "Авторская песня": "singer songwriter", "Русский рэп": "hiphop",
    "Hip-Hop": "hiphop", "Trap": "trap", "Dark Rap": "rap",
    "Pop": "pop", "Rock": "rock", "Alternative": "alternative",
    "Electronic": "electronic", "Deep House": "deep house",
    "Techno": "techno", "Trance": "trance",
    "Drum and Bass": "drum and bass", "Ambient": "ambient",
    "Jazz": "jazz", "Blues": "blues", "Metal": "metal",
    "Folk": "folk", "Classical": "classical", "Reggae": "reggae",
    "R&B": "r&b", "Soul": "soul", "Indie": "indie",
    "Lo-Fi": "lo-fi", "Soundtracks": "soundtrack",
}
_AUDIUS_MOODS = {
    "Грустная музыка": "Melancholy",
    "Романтическая": "Romantic",
    "Ностальгическая": "Sentimental",
    "Энергичная": "Energizing",
    "Танцевальная": "Upbeat",
    "Спокойная": "Peaceful",
    "Мрачная": "Brooding",
    "Агрессивная": "Aggressive",
    "Мотивирующая": "Empowering",
    "Расслабляющая": "Easygoing",
    "Ночная музыка": "Cool",
}
_JAMENDO_MOODS = {
    "Грустная музыка": "sad",
    "Романтическая": "romantic",
    "Ностальгическая": "nostalgia",
    "Энергичная": "energetic",
    "Танцевальная": "dance",
    "Спокойная": "calm",
    "Мрачная": "dark",
    "Агрессивная": "aggressive",
    "Мотивирующая": "motivational",
    "Расслабляющая": "relax",
    "Ночная музыка": "night",
    "Музыка для дороги": "road trip",
}


def _json_request(
    url: str,
    headers: dict[str, str] | None = None,
    data: bytes | None = None,
    timeout: int = 12,
    retries: int = 0,
) -> Any:
    request_headers = {
        "User-Agent": "KRAI-PLAYER/1.0 (+https://github.com/lubovteplakova91-design/KRAI-PLAYER)"
    }
    if headers:
        request_headers.update(headers)
    request = Request(url, headers=request_headers, data=data)
    for attempt in range(max(0, int(retries)) + 1):
        try:
            with urlopen(request, timeout=timeout) as response:
                payload = response.read(8 * 1024 * 1024 + 1)
            if len(payload) > 8 * 1024 * 1024:
                raise OnlineProviderError("Provider response exceeded 8 MiB.")
            return json.loads(payload.decode("utf-8"))
        except HTTPError as exc:
            if exc.code in (429, 503) and attempt < retries:
                retry_after = None
                retry_headers = getattr(exc, "headers", None) or {}
                retry_header = retry_headers.get("Retry-After")
                try:
                    retry_after = float(retry_header)
                except (TypeError, ValueError):
                    try:
                        retry_date = parsedate_to_datetime(retry_header)
                        retry_after = (
                            retry_date.timestamp() - time.time()
                            if retry_date is not None else 2.0
                        )
                    except (TypeError, ValueError, OverflowError):
                        retry_after = 2.0
                retry_after = max(0.0, float(retry_after or 0.0))
                # Do not keep a provider thread asleep for a long server
                # backoff. Report the required delay and let a later search retry.
                if retry_after > 15:
                    raise OnlineProviderError(
                        f"HTTP {exc.code}; provider asks to retry after {retry_after:.0f}s."
                    ) from exc
                time.sleep(retry_after)
                continue
            raise OnlineProviderError(f"HTTP {exc.code} from music provider.") from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise OnlineProviderError(f"Music provider request failed: {exc}") from exc
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise OnlineProviderError("Music provider returned invalid JSON.") from exc
    raise OnlineProviderError("Music provider request failed after retry.")


def _allowed_cc_license(value: str) -> bool:
    """Conservative allowlist: CC BY, CC BY-SA, CC0 and Public Domain Mark."""
    license_url = str(value or "").strip().lower().replace("http://", "https://")
    if not license_url:
        return False
    if "creativecommons.org/publicdomain/zero/" in license_url:
        return True
    if "creativecommons.org/publicdomain/mark/" in license_url:
        return True
    if "creativecommons.org/licenses/by/" in license_url:
        return True
    if "creativecommons.org/licenses/by-sa/" in license_url:
        return True
    return False


def _https_url(value: str) -> bool:
    return isinstance(value, str) and value.startswith("https://")


def _resolve_redirect_url(url: str, headers: dict[str, str] | None = None,
                          timeout: int = 12) -> str:
    """Resolve an authenticated provider redirect without downloading the media."""
    request_headers = {"User-Agent": "KRAI-PLAYER/1.0 (online music client)"}
    if headers:
        request_headers.update(headers)
    request = Request(url, headers=request_headers)
    try:
        with urlopen(request, timeout=timeout) as response:
            final_url = str(response.geturl() or "")
        if not _https_url(final_url):
            raise OnlineProviderError("Provider returned a non-HTTPS stream URL.")
        return final_url
    except HTTPError as exc:
        raise OnlineProviderError(f"HTTP {exc.code} while resolving provider stream.") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise OnlineProviderError(f"Provider stream resolution failed: {exc}") from exc


def _xml_request(url: str, timeout: int = 12) -> ET.Element:
    """Fetch a small RSS/XML catalog response without retrieving media files."""
    request = Request(
        url,
        headers={
            "User-Agent": "KRAI-PLAYER/1.0 (+https://github.com/lubovteplakova91-design/KRAI-PLAYER)",
            "Accept": "application/rss+xml, application/xml, text/xml",
        },
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = response.read(4 * 1024 * 1024 + 1)
        if len(payload) > 4 * 1024 * 1024:
            raise OnlineProviderError("Provider XML response exceeded 4 MiB.")
        return ET.fromstring(payload)
    except HTTPError as exc:
        raise OnlineProviderError(f"HTTP {exc.code} from music provider.") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise OnlineProviderError(f"Music provider request failed: {exc}") from exc
    except ET.ParseError as exc:
        raise OnlineProviderError("Music provider returned invalid XML.") from exc


class CCMixterProvider:
    """Public ccMixter search metadata; direct enclosures are not assumed playable."""

    name = "ccMixter"
    API_BASE = "https://ccmixter.org/api/query"
    DC_NS = "{http://purl.org/dc/elements/1.1/}"
    CC_NS = "{http://creativecommons.org/ns#}"
    RDF_NS = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
    ITUNES_NS = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"

    @staticmethod
    def _duration_ms(value: str) -> int:
        value = str(value or "").strip()
        if not value:
            return 0
        try:
            if ":" in value:
                parts = [float(part) for part in value.split(":")]
                seconds = 0.0
                for part in parts:
                    seconds = seconds * 60 + part
            else:
                seconds = float(value)
            return max(0, int(seconds * 1000))
        except (TypeError, ValueError):
            return 0

    def search(self, query: str, limit: int = 20) -> list[OnlineTrack]:
        query = str(query or "").strip()
        if not query:
            return []
        params = {
            "f": "rss",
            "search": query,
            "search_type": "any",
            "limit": str(max(1, min(20, int(limit)))),
            # ccMixter documents "by" as the commercial-use-compatible
            # Attribution license. NC, ND and Sampling variants are excluded.
            "lic": "by",
        }
        root = _xml_request(self.API_BASE + "?" + urlencode(params))
        channel = root.find("channel")
        if channel is None:
            raise OnlineProviderError("ccMixter returned an RSS feed without a channel.")

        results = []
        seen = set()
        for item in channel.findall("item"):
            title = str(item.findtext("title") or "").strip()
            source_url = str(item.findtext("link") or "").strip()
            guid = str(item.findtext("guid") or source_url).strip()
            creator = str(item.findtext(self.DC_NS + "creator") or "").strip()
            enclosure = item.find("enclosure")
            enclosure_url = str(
                enclosure.get("url") if enclosure is not None else ""
            ).strip()
            # Live audit returned HTTP 403 for ccMixter enclosure URLs. Do not
            # attempt to bypass hotlink restrictions; keep this provider
            # metadata-only until ccMixter authorizes a supported stream path.
            stream_url = ""
            license_node = item.find(self.CC_NS + "license")
            license_url = ""
            if license_node is not None:
                license_url = str(
                    license_node.text
                    or license_node.get(self.RDF_NS + "resource")
                    or ""
                ).strip()
            if (
                not title
                or not source_url.startswith("https://")
                or not _allowed_cc_license(license_url)
                # The source page may be HTTPS while its enclosure is an
                # insecure HTTP hotlink. Keep this item out of search results;
                # do not silently upgrade or proxy an insecure media URL.
                or (enclosure_url and not enclosure_url.startswith("https://"))
            ):
                continue
            identity = guid or source_url
            if identity in seen:
                continue
            seen.add(identity)
            artist = creator or "ccMixter artist"
            duration = self._duration_ms(
                item.findtext(self.ITUNES_NS + "duration") or ""
            )
            results.append(OnlineTrack(
                provider=self.name,
                track_id=identity,
                title=title,
                artist=artist,
                duration_ms=duration,
                artwork_url="",
                stream_url=stream_url,
                source_url=source_url,
                license_url=license_url,
                attribution=f"{artist} — {title} · ccMixter · CC BY ({license_url})",
            ))
            if len(results) >= max(1, min(20, int(limit))):
                break
        return results


class WikimediaCommonsProvider:
    """Search openly licensed audio files on Wikimedia Commons."""

    name = "Wikimedia Commons"
    API_BASE = "https://commons.wikimedia.org/w/api.php"
    AUDIO_EXTENSIONS = {
        ".aac", ".flac", ".m4a", ".mp3", ".oga", ".ogg", ".opus", ".wav"
    }

    @staticmethod
    def _plain_text(value: Any) -> str:
        value = str(value or "")
        value = html.unescape(re.sub(r"<[^>]*>", " ", value))
        return re.sub(r"\s+", " ", value).strip()

    @staticmethod
    def _meta_value(metadata: dict, key: str) -> str:
        value = metadata.get(key, {})
        if isinstance(value, dict):
            return str(value.get("value") or "")
        return str(value or "")

    def search(self, query: str, limit: int = 20) -> list[OnlineTrack]:
        query = str(query or "").strip()
        if not query:
            return []
        limit = max(1, min(8, int(limit)))
        params = [
            ("action", "query"),
            ("format", "json"),
            ("formatversion", "2"),
            ("maxlag", "5"),
            ("generator", "search"),
            ("gsrnamespace", "6"),
            ("gsrlimit", str(limit)),
            ("gsrsearch", f"{query} filetype:audio"),
            ("prop", "imageinfo"),
            ("iiprop", "url|mime|mediatype|extmetadata"),
        ]
        data = _json_request(
            self.API_BASE + "?" + urlencode(params),
            timeout=8,
            retries=1,
        )
        pages = (data.get("query") or {}).get("pages", [])
        if isinstance(pages, dict):
            pages = list(pages.values())
        if not isinstance(pages, list):
            return []

        results = []
        seen = set()
        for page in pages:
            if not isinstance(page, dict):
                continue
            page_title = str(page.get("title") or "").strip()
            page_id = str(page.get("pageid") or page_title)
            imageinfo = page.get("imageinfo") or []
            if not page_title or not imageinfo or not isinstance(imageinfo[0], dict):
                continue
            info = imageinfo[0]
            stream_url = str(info.get("url") or "").strip()
            mime = str(info.get("mime") or "").lower()
            filename = page_title.rsplit("/", 1)[-1]
            extension = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
            if (
                not stream_url.startswith("https://")
                or not mime.startswith("audio/")
                or extension not in self.AUDIO_EXTENSIONS
                or page_id in seen
            ):
                continue
            metadata = info.get("extmetadata") or {}
            if not isinstance(metadata, dict):
                continue
            if self._meta_value(metadata, "NonFree").strip().lower() in {"true", "1", "yes"}:
                continue
            license_url = self._meta_value(metadata, "LicenseUrl").strip()
            license_url = license_url.replace(
                "http://creativecommons.org/", "https://creativecommons.org/"
            )
            if not _allowed_cc_license(license_url):
                continue

            raw_title = self._meta_value(metadata, "ObjectName")
            title = self._plain_text(raw_title) or self._plain_text(filename.rsplit(".", 1)[0])
            artist = self._plain_text(
                self._meta_value(metadata, "Artist")
                or self._meta_value(metadata, "Credit")
            ) or "Wikimedia Commons contributor"
            attribution = self._plain_text(self._meta_value(metadata, "Attribution"))
            if not attribution:
                attribution = f"{artist} — {title} · Wikimedia Commons · {license_url}"
            try:
                duration_ms = max(0, int(float(info.get("duration") or 0) * 1000))
            except (TypeError, ValueError):
                duration_ms = 0
            source_url = (
                "https://commons.wikimedia.org/wiki/"
                + quote(page_title.replace(" ", "_"), safe=":_()")
            )
            results.append(OnlineTrack(
                provider=self.name,
                track_id=page_id,
                title=title,
                artist=artist,
                duration_ms=duration_ms,
                artwork_url="",
                stream_url=stream_url,
                source_url=source_url,
                license_url=license_url,
                attribution=attribution,
            ))
            seen.add(page_id)
            if len(results) >= limit:
                break
        return results


class InternetArchiveProvider:
    name = "Internet Archive"

    def search(self, query: str, limit: int = 20) -> list[OnlineTrack]:
        query = str(query or "").strip()
        if not query:
            return []
        # IA requires one metadata request per item to verify the license and
        # exact file. Search a bounded candidate window, then resolve metadata
        # concurrently; this preserves recall without serially probing 50 files.
        limit = max(1, min(8, int(limit)))
        candidate_limit = min(24, max(12, limit * 3))
        escaped = "".join(
            ("\\" + char) if char in '+-&|!(){}[]^"~*?:\\/' else char
            for char in query
        )
        exact_query = (
            f'title:"{escaped}" OR creator:"{escaped}" OR album:"{escaped}"'
        )
        if len(query.split()) == 1 and len(query) >= 3:
            partial_query = (
                f'title:{escaped}* OR creator:{escaped}* OR album:{escaped}*'
            )
            search_query = f'mediatype:audio AND ({exact_query} OR {partial_query})'
        else:
            search_query = f'mediatype:audio AND ({exact_query})'
        params = [
            ("q", search_query),
            ("fl[]", "identifier"),
            ("fl[]", "title"),
            ("fl[]", "creator"),
            ("fl[]", "album"),
            ("fl[]", "licenseurl"),
            ("rows", str(candidate_limit)),
            ("page", "1"),
            ("output", "json"),
        ]
        data = _json_request(
            "https://archive.org/advancedsearch.php?" + urlencode(params),
            timeout=8,
        )
        docs = data.get("response", {}).get("docs", []) if isinstance(data, dict) else []
        candidates = [
            doc for doc in docs[:candidate_limit]
            if isinstance(doc, dict) and str(doc.get("identifier") or "").strip()
        ]
        if not candidates:
            return []

        def fetch_metadata(doc):
            identifier = str(doc.get("identifier") or "").strip()
            try:
                metadata = _json_request(
                    "https://archive.org/metadata/" + quote(identifier, safe=""),
                    timeout=5,
                )
                return doc, metadata
            except OnlineProviderError:
                return doc, None

        # Eight concurrent metadata calls keep the worst-case 24-item window
        # within the online search deadline (8s search + 3x5s metadata waves).
        with ThreadPoolExecutor(max_workers=min(8, len(candidates))) as executor:
            metadata_pairs = list(executor.map(fetch_metadata, candidates))

        results = []
        for doc, metadata in metadata_pairs:
            if not isinstance(metadata, dict):
                continue
            meta = metadata.get("metadata", {})
            meta = meta if isinstance(meta, dict) else {}
            license_url = str(meta.get("licenseurl") or doc.get("licenseurl") or "")
            if not _allowed_cc_license(license_url):
                continue
            files = metadata.get("files", [])
            audio_file = None
            for file_info in files if isinstance(files, list) else []:
                if not isinstance(file_info, dict):
                    continue
                filename = str(file_info.get("name") or "")
                fmt = str(file_info.get("format") or "").lower()
                if filename.lower().endswith(".mp3") and (
                    "mp3" in fmt or not fmt
                ) and not file_info.get("private"):
                    audio_file = file_info
                    break
            if not audio_file:
                continue
            identifier = str(doc.get("identifier") or "").strip()
            filename = str(audio_file["name"])
            stream_url = (
                "https://archive.org/download/"
                + quote(identifier, safe="")
                + "/"
                + quote(filename, safe="/")
            )
            if not _https_url(stream_url):
                continue
            try:
                duration_ms = int(
                    float(audio_file.get("length") or meta.get("runtime") or 0) * 1000
                )
            except (TypeError, ValueError):
                duration_ms = 0
            title = str(meta.get("title") or doc.get("title") or filename)
            creator = meta.get("creator") or doc.get("creator") or "Unknown artist"
            artist = ", ".join(map(str, creator)) if isinstance(creator, list) else str(creator)
            results.append(OnlineTrack(
                provider=self.name,
                track_id=identifier,
                title=title,
                artist=artist,
                duration_ms=max(0, duration_ms),
                artwork_url=f"https://archive.org/services/img/{quote(identifier, safe='')}",
                stream_url=stream_url,
                source_url=f"https://archive.org/details/{quote(identifier, safe='')}",
                license_url=license_url,
                attribution=f"{artist} — {title} · Internet Archive · {license_url}",
            ))
            if len(results) >= limit:
                break
        return results


class JamendoProvider:
    name = "Jamendo"
    search_filter_keys = frozenset({"genre", "mood"})
    supports_pagination = True

    def __init__(self, client_id: str | None = None):
        self.client_id = client_id or os.environ.get("KRAI_JAMENDO_CLIENT_ID", "")

    def search(
        self,
        query: str,
        limit: int = 20,
        filters: dict[str, Any] | None = None,
        offset: int = 0,
    ) -> list[OnlineTrack]:
        if not self.client_id:
            raise OnlineProviderError("Jamendo requires KRAI_JAMENDO_CLIENT_ID.")
        filters = filters or {}
        params = {
            "client_id": self.client_id,
            "format": "json",
            "limit": max(1, min(50, int(limit))),
            "offset": max(0, int(offset)),
            "search": str(query or "").strip(),
            "audioformat": "mp32",
            "type": "single albumtrack",
            "ccnc": "false",
            "ccnd": "false",
            "include": "licenses musicinfo",
        }
        genre = str(filters.get("genre") or "").strip()
        mood = str(filters.get("mood") or "").strip()
        if genre:
            genre_tag = _JAMENDO_GENRES.get(genre)
            if not genre_tag:
                raise OnlineProviderError(
                    f"Jamendo не знает жанровый тег для категории «{genre}»."
                )
            params["tags"] = genre_tag
        if mood:
            mood_tag = _JAMENDO_MOODS.get(mood)
            if not mood_tag:
                raise OnlineProviderError(
                    f"Jamendo не знает тег настроения «{mood}»."
                )
            params["fuzzytags"] = mood_tag
        data = _json_request(
            "https://api.jamendo.com/v3.0/tracks/?" + urlencode(params, doseq=True)
        )
        results = []
        for item in data.get("results", []) if isinstance(data, dict) else []:
            license_url = str(item.get("license_ccurl") or "")
            stream_url = str(item.get("audio") or "")
            if not _allowed_cc_license(license_url) or not _https_url(stream_url):
                continue
            track_id = str(item.get("id") or "")
            if not track_id:
                continue
            try:
                duration_ms = int(float(item.get("duration") or 0) * 1000)
            except (TypeError, ValueError):
                duration_ms = 0
            title = str(item.get("name") or "Untitled")
            artist = str(item.get("artist_name") or "Unknown artist")
            source_url = str(item.get("shareurl") or f"https://www.jamendo.com/track/{track_id}")
            results.append(OnlineTrack(
                provider=self.name,
                track_id=track_id,
                title=title,
                artist=artist,
                duration_ms=max(0, duration_ms),
                artwork_url=str(item.get("image") or item.get("album_image") or ""),
                stream_url=stream_url,
                source_url=source_url,
                license_url=license_url,
                attribution=f"{artist} — {title} · Jamendo · {license_url}",
            ))
        return results


class AudiusProvider:
    name = "Audius"
    API_BASE = "https://api.audius.co/v1"
    search_filter_keys = frozenset({"genre", "mood"})
    supports_pagination = True

    def __init__(self, api_key: str | None = None):
        self.api_key = api_key or os.environ.get("KRAI_AUDIUS_API_KEY", "")

    def search(
        self,
        query: str,
        limit: int = 20,
        filters: dict[str, Any] | None = None,
        offset: int = 0,
    ) -> list[OnlineTrack]:
        filters = filters or {}
        params: dict[str, Any] = {
            "query": str(query or "").strip(),
            "limit": max(1, min(50, int(limit))),
            "offset": max(0, int(offset)),
            "sort_method": "relevant",
        }
        genre = str(filters.get("genre") or "").strip()
        mood = str(filters.get("mood") or "").strip()
        if genre:
            genre_value = _AUDIUS_GENRES.get(genre)
            if not genre_value:
                raise OnlineProviderError(
                    f"Audius не поддерживает жанровую категорию «{genre}»."
                )
            params["genre"] = [genre_value]
        if mood:
            mood_value = _AUDIUS_MOODS.get(mood)
            if not mood_value:
                raise OnlineProviderError(
                    f"Audius не поддерживает настроение «{mood}»."
                )
            params["mood"] = [mood_value]
        # Audius REST API authenticates application requests with x-api-key.
        # Public read-only search may omit the key; a configured key must not
        # be sent as an OAuth Bearer token (that is a different auth flow).
        headers = {"x-api-key": self.api_key} if self.api_key else {}
        data = _json_request(
            self.API_BASE + "/tracks/search?" + urlencode(params, doseq=True),
            headers=headers,
        )
        tracks = data.get("data", []) if isinstance(data, dict) else []
        results = []
        for item in tracks:
            license_code = str(item.get("license") or "").strip().lower().replace("_", "-").replace(" ", "-")
            license_map = {
                "cc-by": "https://creativecommons.org/licenses/by/4.0/",
                "cc-by-3.0": "https://creativecommons.org/licenses/by/3.0/",
                "cc-by-4.0": "https://creativecommons.org/licenses/by/4.0/",
                "cc-by-sa": "https://creativecommons.org/licenses/by-sa/4.0/",
                "cc-by-sa-3.0": "https://creativecommons.org/licenses/by-sa/3.0/",
                "cc-by-sa-4.0": "https://creativecommons.org/licenses/by-sa/4.0/",
                "cc0": "https://creativecommons.org/publicdomain/zero/1.0/",
                "cc0-1.0": "https://creativecommons.org/publicdomain/zero/1.0/",
                "public-domain": "https://creativecommons.org/publicdomain/mark/1.0/",
                "public-domain-mark": "https://creativecommons.org/publicdomain/mark/1.0/",
            }
            # Audius' Open Music License explicitly grants Music Players
            # the right to stream default-licensed tracks through the API.
            # Creator opt-outs and gated/private tracks are still rejected below.
            if license_code == "all-rights-reserved":
                license_url = "https://openaudiofoundation.org/open-music-license.pdf"
                license_name = "Audius Open Music License"
            else:
                license_url = license_map.get(license_code)
                license_name = ""
            if not license_url or not item.get("is_streamable", False):
                continue
            if item.get("is_stream_gated") or item.get("is_private") or not item.get("is_available", True):
                continue
            track_id = str(item.get("id") or "")
            if not track_id:
                continue
            duration_ms = max(0, int(float(item.get("duration") or 0) * 1000))
            user = item.get("user") or {}
            artist = str(user.get("name") or user.get("handle") or "Unknown artist")
            artwork = item.get("artwork") or {}
            artwork_url = str(artwork.get("150x150") or artwork.get("480x480") or "")
            stream_url = self.API_BASE + f"/tracks/{quote(track_id, safe='')}/stream"
            source_url = str(item.get("permalink") or "").strip()
            if source_url.startswith("/"):
                source_url = "https://audius.co" + source_url
            elif not source_url.startswith("https://"):
                source_url = f"https://audius.co/{quote(track_id, safe='')}"
            results.append(OnlineTrack(
                provider=self.name,
                track_id=track_id,
                title=str(item.get("title") or "Untitled"),
                artist=artist,
                duration_ms=duration_ms,
                artwork_url=artwork_url,
                stream_url=stream_url,
                source_url=source_url,
                license_url=license_url,
                attribution=(
                    f"{artist} — {item.get('title', 'Untitled')} · Audius"
                    + (f" · {license_name}" if license_name else "")
                    + f" · {license_url}"
                ),
            ))
        return results


class SoundCloudProvider:
    name = "SoundCloud"
    API_BASE = "https://api.soundcloud.com"

    def __init__(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        aggregation_approved: bool | None = None,
    ):
        self.client_id = client_id or os.environ.get("KRAI_SOUNDCLOUD_CLIENT_ID", "")
        self.client_secret = client_secret or os.environ.get("KRAI_SOUNDCLOUD_CLIENT_SECRET", "")
        approval_value = os.environ.get("KRAI_SOUNDCLOUD_AGGREGATION_APPROVED", "")
        self.aggregation_approved = (
            approval_value.strip().lower() in {"1", "true", "yes"}
            if aggregation_approved is None else bool(aggregation_approved)
        )
        self._access_token = ""
        self._token_expires_at = 0.0

    def _get_access_token(self) -> str:
        if not self.client_id or not self.client_secret:
            raise OnlineProviderError(
                "SoundCloud requires KRAI_SOUNDCLOUD_CLIENT_ID and KRAI_SOUNDCLOUD_CLIENT_SECRET."
            )
        if self._access_token and time.time() < self._token_expires_at - 60:
            return self._access_token
        credentials = base64.b64encode(
            f"{self.client_id}:{self.client_secret}".encode("utf-8")
        ).decode("ascii")
        body = urlencode({"grant_type": "client_credentials"}).encode("ascii")
        data = _json_request(
            "https://secure.soundcloud.com/oauth/token",
            headers={
                "Authorization": "Basic " + credentials,
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json; charset=utf-8",
            },
            data=body,
        )
        self._access_token = str(data.get("access_token") or "")
        self._token_expires_at = time.time() + int(data.get("expires_in") or 3600)
        if not self._access_token:
            raise OnlineProviderError("SoundCloud did not return an access token.")
        return self._access_token

    def search(self, query: str, limit: int = 20) -> list[OnlineTrack]:
        if not self.aggregation_approved:
            raise OnlineProviderError(
                "SoundCloud API is disabled for multi-source on-demand aggregation. "
                "SoundCloud API Terms prohibit this use without separate written approval. "
                "Only set KRAI_SOUNDCLOUD_AGGREGATION_APPROVED=1 after that approval is obtained."
            )
        token = self._get_access_token()
        params = {
            "q": str(query or "").strip(),
            "limit": max(1, min(50, int(limit))),
            "access": "playable",
        }
        headers = {"Authorization": "OAuth " + token, "Accept": "application/json; charset=utf-8"}
        data = _json_request(self.API_BASE + "/tracks?" + urlencode(params), headers=headers)
        results = []
        for item in data if isinstance(data, list) else []:
            if item.get("access") != "playable" or not item.get("streamable", False):
                continue
            license_value = str(item.get("license") or "").strip().lower().replace("_", "-").replace(" ", "-")
            license_map = {
                "cc-by": "https://creativecommons.org/licenses/by/4.0/",
                "cc-by-sa": "https://creativecommons.org/licenses/by-sa/4.0/",
                "cc0": "https://creativecommons.org/publicdomain/zero/1.0/",
            }
            license_url = license_map.get(license_value)
            if not license_url:
                continue
            # SoundCloud's current API identifies resources by URN. Prefer
            # that canonical identifier (e.g. soundcloud:tracks:...) and retain
            # numeric IDs only for older responses that omit the URN.
            track_id = str(item.get("urn") or item.get("id") or "").strip()
            if not track_id:
                continue
            try:
                # SoundCloud deprecated MP3/Opus HLS transcodings after
                # 2025-12-31. Prefer current AAC HLS, then its lower-bitrate
                # fallback; retain MP3 only for older API deployments.
                # Resolve the selected API URL without reading audio bytes here.
                stream_data = _json_request(
                    self.API_BASE + "/tracks/" + quote(track_id, safe=":") + "/streams",
                    headers=headers,
                )
                stream_endpoint = ""
                if isinstance(stream_data, dict):
                    stream_endpoint = str(
                        stream_data.get("hls_aac_160_url")
                        or stream_data.get("hls_aac_96_url")
                        or stream_data.get("hls_mp3_128_url")
                        or ""
                    ).strip()
                if not stream_endpoint or not _https_url(stream_endpoint):
                    continue
                stream_url = _resolve_redirect_url(stream_endpoint, headers=headers)
            except OnlineProviderError:
                continue
            if not _https_url(stream_url):
                continue
            user = item.get("user") or {}
            artist = str(user.get("username") or "Unknown artist")
            title = str(item.get("title") or "Untitled")
            try:
                duration_ms = max(0, int(item.get("duration") or 0))
            except (TypeError, ValueError):
                duration_ms = 0
            results.append(OnlineTrack(
                provider=self.name,
                track_id=track_id,
                title=title,
                artist=artist,
                duration_ms=duration_ms,
                artwork_url=str(item.get("artwork_url") or ""),
                stream_url=stream_url,
                source_url=str(item.get("permalink_url") or ""),
                license_url=license_url,
                attribution=f"{artist} — {title} · SoundCloud · {license_url}",
            ))
        return results



class LastFmProvider:
    """Metadata-only track search; Last.fm does not provide playable audio streams."""

    name = "Last.fm"

    def __init__(self, api_key: str | None = None):
        self.api_key = api_key or os.environ.get("KRAI_LASTFM_API_KEY", "")

    def search(self, query: str, limit: int = 50) -> list[OnlineTrack]:
        if not self.api_key:
            raise OnlineProviderError("Last.fm requires KRAI_LASTFM_API_KEY.")
        params = {
            "method": "track.search",
            "track": str(query or "").strip(),
            "api_key": self.api_key,
            "format": "json",
            "limit": max(1, min(50, int(limit))),
            "page": "1",
        }
        data = _json_request("https://ws.audioscrobbler.com/2.0/?" + urlencode(params))
        if isinstance(data, dict) and data.get("error"):
            raise OnlineProviderError(
                f"Last.fm API error {data.get('error')}: {data.get('message', 'unknown error')}"
            )
        matches = (
            data.get("results", {}).get("trackmatches", {}).get("track", [])
            if isinstance(data, dict) else []
        )
        if isinstance(matches, dict):
            matches = [matches]
        results = []
        for item in matches if isinstance(matches, list) else []:
            title = str(item.get("name") or "").strip()
            artist = str(item.get("artist") or "").strip()
            if not title or not artist:
                continue
            images = item.get("image") or []
            artwork = ""
            for preferred in ("extralarge", "large", "medium", "small"):
                artwork = next(
                    (str(image.get("#text") or "") for image in images
                     if image.get("size") == preferred and image.get("#text")),
                    "",
                )
                if artwork:
                    break
            duration = 0
            try:
                duration = max(0, int(item.get("duration") or 0))
            except (TypeError, ValueError):
                pass
            source_url = str(item.get("url") or "")
            results.append(OnlineTrack(
                provider=self.name,
                track_id=str(item.get("mbid") or f"{artist}:{title}"),
                title=title,
                artist=artist,
                duration_ms=duration,
                artwork_url=artwork,
                stream_url="",
                source_url=source_url,
                license_url="",
                attribution="Метаданные Last.fm · аудиопоток не предоставляется",
            ))
        return results


    def _call_api(self, method: str, **params) -> dict[str, Any]:
        if not self.api_key:
            raise OnlineProviderError("Last.fm requires KRAI_LASTFM_API_KEY.")
        request_params = {
            "method": method,
            "api_key": self.api_key,
            "format": "json",
            **params,
        }
        data = _json_request(
            "https://ws.audioscrobbler.com/2.0/?" + urlencode(request_params)
        )
        if isinstance(data, dict) and data.get("error"):
            raise OnlineProviderError(
                f"Last.fm API error {data.get('error')}: {data.get('message', 'unknown error')}"
            )
        if not isinstance(data, dict):
            raise OnlineProviderError("Last.fm returned an unexpected response.")
        return data

    @staticmethod
    def _recommendation_track(item: dict[str, Any]) -> OnlineTrack | None:
        title = str(item.get("name") or "").strip()
        artist_data = item.get("artist") or {}
        artist = str(
            artist_data.get("name") if isinstance(artist_data, dict)
            else artist_data or ""
        ).strip()
        if not title or not artist:
            return None
        images = item.get("image") or []
        artwork = ""
        for preferred in ("extralarge", "large", "medium", "small"):
            artwork = next(
                (str(image.get("#text") or "") for image in images
                 if image.get("size") == preferred and image.get("#text")),
                "",
            )
            if artwork:
                break
        try:
            duration = max(0, int(item.get("duration") or 0))
        except (TypeError, ValueError):
            duration = 0
        return OnlineTrack(
            provider="Last.fm",
            track_id=str(item.get("mbid") or f"{artist}:{title}"),
            title=title,
            artist=artist,
            duration_ms=duration,
            artwork_url=artwork,
            stream_url="",
            source_url=str(item.get("url") or ""),
            license_url="",
            attribution="Рекомендация Last.fm · метаданные, аудиопоток не предоставляется",
            album=str(item.get("album") or ""),
        )

    def similar_tracks(self, artist: str, track: str, limit: int = 20) -> list[OnlineTrack]:
        artist = str(artist or "").strip()
        track = str(track or "").strip()
        if not artist or not track:
            raise OnlineProviderError("Для поиска похожих композиций нужны исполнитель и название.")
        data = self._call_api(
            "track.getSimilar", artist=artist, track=track,
            limit=max(1, min(50, int(limit))),
        )
        matches = data.get("similartracks", {}).get("track", [])
        if isinstance(matches, dict):
            matches = [matches]
        results = []
        for item in matches if isinstance(matches, list) else []:
            parsed = self._recommendation_track(item)
            if parsed:
                results.append(parsed)
        return results

    def similar_artists(self, artist: str, limit: int = 20) -> list[dict[str, Any]]:
        artist = str(artist or "").strip()
        if not artist:
            raise OnlineProviderError("Укажите исполнителя для поиска похожих артистов.")
        data = self._call_api(
            "artist.getSimilar", artist=artist, limit=max(1, min(50, int(limit))),
        )
        matches = data.get("similarartists", {}).get("artist", [])
        if isinstance(matches, dict):
            matches = [matches]
        results = []
        for item in matches if isinstance(matches, list) else []:
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            try:
                score = float(item.get("match") or 0)
            except (TypeError, ValueError):
                score = 0.0
            results.append({
                "provider": "Last.fm", "kind": "artist", "name": name,
                "match": max(0.0, min(1.0, score)),
                "source_url": str(item.get("url") or ""),
                "artwork_url": next(
                    (str(img.get("#text") or "") for img in reversed(item.get("image") or [])
                     if img.get("#text")), ""
                ),
                "playback_status": "metadata_only",
            })
        return results

    def top_albums(self, artist: str, limit: int = 20) -> list[dict[str, Any]]:
        artist = str(artist or "").strip()
        if not artist:
            raise OnlineProviderError("Укажите исполнителя для поиска альбомов.")
        data = self._call_api(
            "artist.getTopAlbums", artist=artist, limit=max(1, min(50, int(limit))),
        )
        matches = data.get("topalbums", {}).get("album", [])
        if isinstance(matches, dict):
            matches = [matches]
        results = []
        for item in matches if isinstance(matches, list) else []:
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            artist_data = item.get("artist") or {}
            artist_name = str(
                artist_data.get("name") if isinstance(artist_data, dict)
                else artist_data or artist
            )
            results.append({
                "provider": "Last.fm", "kind": "album", "name": name,
                "artist": artist_name, "source_url": str(item.get("url") or ""),
                "artwork_url": next(
                    (str(img.get("#text") or "") for img in reversed(item.get("image") or [])
                     if img.get("#text")), ""
                ),
                "playback_status": "metadata_only",
            })
        return results

    def tag_top_tracks(self, tag: str, limit: int = 30) -> list[OnlineTrack]:
        tag = str(tag or "").strip()
        if not tag:
            raise OnlineProviderError("Укажите музыкальный тег.")
        data = self._call_api(
            "tag.getTopTracks", tag=tag, limit=max(1, min(50, int(limit))),
        )
        matches = data.get("tracks", {}).get("track", [])
        if isinstance(matches, dict):
            matches = [matches]
        results = []
        for item in matches if isinstance(matches, list) else []:
            parsed = self._recommendation_track(item)
            if parsed:
                results.append(parsed)
        return results

    def album_search(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        query = str(query or "").strip()
        if not query:
            return []
        data = self._call_api("album.search", album=query, limit=max(1, min(50, int(limit))))
        matches = data.get("results", {}).get("albummatches", {}).get("album", [])
        if isinstance(matches, dict):
            matches = [matches]
        results = []
        for item in matches if isinstance(matches, list) else []:
            name = str(item.get("name") or "").strip()
            artist = str(item.get("artist") or "").strip()
            if not name or not artist:
                continue
            results.append({
                "provider": "Last.fm", "kind": "album", "name": name,
                "artist": artist, "source_url": str(item.get("url") or ""),
                "artwork_url": next(
                    (str(img.get("#text") or "") for img in reversed(item.get("image") or [])
                     if img.get("#text")), ""
                ),
                "playback_status": "metadata_only",
            })
        return results


_musicbrainz_lock = Lock()
_musicbrainz_last_request = 0.0


def _musicbrainz_request(url: str) -> Any:
    """Respect MusicBrainz' global one-request-per-second client guideline."""
    global _musicbrainz_last_request
    with _musicbrainz_lock:
        delay = 1.0 - (time.monotonic() - _musicbrainz_last_request)
        if delay > 0:
            time.sleep(delay)
        try:
            return _json_request(
                url,
                headers={"Accept": "application/json"},
                timeout=8,
                retries=1,
            )
        finally:
            _musicbrainz_last_request = time.monotonic()


class MusicBrainzProvider:
    """Metadata-only recording search; MusicBrainz does not host audio streams."""

    name = "MusicBrainz"
    API_BASE = "https://musicbrainz.org/ws/2"

    def search(self, query: str, limit: int = 50) -> list[OnlineTrack]:
        query = str(query or "").strip()
        if not query:
            return []
        params = {
            "query": query,
            "fmt": "json",
            "limit": max(1, min(100, int(limit))),
            "offset": "0",
        }
        data = _musicbrainz_request(
            self.API_BASE + "/recording/?" + urlencode(params)
        )
        recordings = data.get("recordings", []) if isinstance(data, dict) else []
        results = []
        for item in recordings if isinstance(recordings, list) else []:
            title = str(item.get("title") or "").strip()
            artist_names = []
            for credit in item.get("artist-credit", []) or []:
                if isinstance(credit, str):
                    artist_names.append(credit)
                elif isinstance(credit, dict):
                    artist = credit.get("artist") or {}
                    name = credit.get("name") or artist.get("name")
                    if name:
                        artist_names.append(str(name))
            artist = ", ".join(artist_names) or "Unknown artist"
            if not title:
                continue
            try:
                duration = max(0, int(item.get("length") or 0))
            except (TypeError, ValueError):
                duration = 0
            recording_id = str(item.get("id") or f"{artist}:{title}")
            releases = item.get("releases") or []
            album = str(releases[0].get("title") or "") if releases else ""
            release_id = str(releases[0].get("id") or "") if releases else ""
            artwork = (
                f"https://coverartarchive.org/release/{quote(release_id, safe='')}/front-250"
                if release_id else ""
            )
            results.append(OnlineTrack(
                provider=self.name,
                track_id=recording_id,
                title=title,
                artist=artist,
                duration_ms=duration,
                artwork_url=artwork,
                stream_url="",
                source_url=f"https://musicbrainz.org/recording/{quote(recording_id, safe='')}",
                license_url="",
                attribution="Метаданные MusicBrainz · аудиопоток не предоставляется",
                album=album,
            ))
        return results


class AppleItunesProvider:
    """Metadata search; Apple preview clips are never exposed as playable streams."""

    name = "Apple iTunes"
    API_BASE = "https://itunes.apple.com/search"

    def __init__(self, country: str | None = None):
        self.country = str(
            country or os.environ.get("KRAI_ITUNES_COUNTRY", "RU")
        ).upper()

    def search(self, query: str, limit: int = 50) -> list[OnlineTrack]:
        query = str(query or "").strip()
        if not query:
            return []
        params = {
            "term": query,
            "entity": "song",
            "limit": max(1, min(200, int(limit))),
            "country": self.country,
        }
        data = _json_request(self.API_BASE + "?" + urlencode(params))
        items = data.get("results", []) if isinstance(data, dict) else []
        results = []
        for item in items if isinstance(items, list) else []:
            title = str(item.get("trackName") or "").strip()
            artist = str(item.get("artistName") or "").strip()
            track_id = str(item.get("trackId") or "")
            if not title or not artist or not track_id:
                continue
            try:
                duration = max(0, int(item.get("trackTimeMillis") or 0))
            except (TypeError, ValueError):
                duration = 0
            artwork = str(item.get("artworkUrl100") or "")
            # Apple permits previews for promotion near a store badge, not as
            # a substitute for an in-app on-demand music service.
            preview = str(item.get("previewUrl") or "")
            results.append(OnlineTrack(
                provider=self.name,
                track_id=track_id,
                title=title,
                artist=artist,
                duration_ms=duration,
                artwork_url=artwork,
                stream_url="",
                source_url=str(item.get("trackViewUrl") or ""),
                license_url="",
                attribution="Каталожные данные Apple · preview не используется для воспроизведения",
                album=str(item.get("collectionName") or ""),
                preview_url=preview,
            ))
        return results


def create_online_providers(credentials: dict[str, str] | None = None) -> dict[str, object]:
    # SoundCloud remains visible but its API is disabled by default: its terms
    # prohibit multi-source on-demand aggregation without separate written approval.
    credentials = credentials or {}
    return {
        "Internet Archive": InternetArchiveProvider(),
        "Jamendo": JamendoProvider(client_id=credentials.get("jamendo_client_id")),
        "SoundCloud": SoundCloudProvider(
            client_id=credentials.get("soundcloud_client_id"),
            client_secret=credentials.get("soundcloud_client_secret"),
        ),
        "Audius": AudiusProvider(api_key=credentials.get("audius_api_key")),
        "ccMixter": CCMixterProvider(),
        "Wikimedia Commons": WikimediaCommonsProvider(),
        "MusicBrainz": MusicBrainzProvider(),
        "Last.fm": LastFmProvider(api_key=credentials.get("lastfm_api_key")),
        "Apple iTunes": AppleItunesProvider(),
    }
