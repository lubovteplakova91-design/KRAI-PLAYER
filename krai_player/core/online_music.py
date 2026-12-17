"""Legal-aware online music search adapters.

Only tracks with a known, explicitly permitted licence/access status are returned
as playable. The module resolves stream URLs but never downloads audio files.
"""
from __future__ import annotations

import base64
import json
import os
import time
from dataclasses import dataclass
from typing import Any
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
            "media_type": "audio",
            "is_online": True,
        }


def _json_request(url: str, headers: dict[str, str] | None = None,
                  data: bytes | None = None, timeout: int = 12) -> Any:
    request_headers = {"User-Agent": "KRAI-PLAYER/1.0 (online music client)"}
    if headers:
        request_headers.update(headers)
    request = Request(url, headers=request_headers, data=data)
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = response.read(8 * 1024 * 1024 + 1)
        if len(payload) > 8 * 1024 * 1024:
            raise OnlineProviderError("Provider response exceeded 8 MiB.")
        return json.loads(payload.decode("utf-8"))
    except HTTPError as exc:
        raise OnlineProviderError(f"HTTP {exc.code} from music provider.") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise OnlineProviderError(f"Music provider request failed: {exc}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise OnlineProviderError("Music provider returned invalid JSON.") from exc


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


class InternetArchiveProvider:
    name = "Internet Archive"

    def search(self, query: str, limit: int = 20) -> list[OnlineTrack]:
        query = str(query or "").strip()
        if not query:
            return []
        limit = max(1, min(50, int(limit)))
        # Escape Lucene operators so user input cannot alter the API query.
        escaped = "".join(
            ("\\" + char) if char in '+-&|!(){}[]^"~*?:\\/' else char
            for char in query
        )
        exact_query = (
            f'title:"{escaped}" OR creator:"{escaped}" OR album:"{escaped}"'
        )
        # A single token is also searched as a prefix, allowing partial-title
        # queries such as "Rhaps" or "Bohem" without scraping the website.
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
            ("rows", str(limit)),
            ("page", "1"),
            ("output", "json"),
        ]
        data = _json_request("https://archive.org/advancedsearch.php?" + urlencode(params))
        docs = data.get("response", {}).get("docs", []) if isinstance(data, dict) else []
        results = []
        for doc in docs:
            identifier = str(doc.get("identifier") or "").strip()
            if not identifier:
                continue
            try:
                metadata = _json_request(
                    "https://archive.org/metadata/" + quote(identifier, safe="")
                )
            except OnlineProviderError:
                continue
            meta = metadata.get("metadata", {}) if isinstance(metadata, dict) else {}
            license_url = str(meta.get("licenseurl") or doc.get("licenseurl") or "")
            if not _allowed_cc_license(license_url):
                continue
            files = metadata.get("files", []) if isinstance(metadata, dict) else []
            audio_file = None
            for file_info in files:
                filename = str(file_info.get("name") or "")
                fmt = str(file_info.get("format") or "").lower()
                if filename.lower().endswith(".mp3") and (
                    "mp3" in fmt or not fmt
                ) and not file_info.get("private"):
                    audio_file = file_info
                    break
            if not audio_file:
                continue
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
                duration_ms = int(float(audio_file.get("length") or meta.get("runtime") or 0) * 1000)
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
        return results


class JamendoProvider:
    name = "Jamendo"

    def __init__(self, client_id: str | None = None):
        self.client_id = client_id or os.environ.get("KRAI_JAMENDO_CLIENT_ID", "")

    def search(self, query: str, limit: int = 20) -> list[OnlineTrack]:
        if not self.client_id:
            raise OnlineProviderError("Jamendo requires KRAI_JAMENDO_CLIENT_ID.")
        params = {
            "client_id": self.client_id,
            "format": "json",
            "limit": max(1, min(50, int(limit))),
            "search": str(query or "").strip(),
            "audioformat": "mp32",
            "type": "single albumtrack",
            "include": "musicinfo",
        }
        data = _json_request("https://api.jamendo.com/v3.0/tracks/?" + urlencode(params))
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

    def __init__(self, api_key: str | None = None):
        self.api_key = api_key or os.environ.get("KRAI_AUDIUS_API_KEY", "")

    def search(self, query: str, limit: int = 20) -> list[OnlineTrack]:
        params = {"query": str(query or "").strip(), "limit": max(1, min(50, int(limit)))}
        # Audius REST API authenticates application requests with x-api-key.
        # Public read-only search may omit the key; a configured key must not
        # be sent as an OAuth Bearer token (that is a different auth flow).
        headers = {"x-api-key": self.api_key} if self.api_key else {}
        data = _json_request(self.API_BASE + "/tracks/search?" + urlencode(params), headers=headers)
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
            results.append(OnlineTrack(
                provider=self.name,
                track_id=track_id,
                title=str(item.get("title") or "Untitled"),
                artist=artist,
                duration_ms=duration_ms,
                artwork_url=artwork_url,
                stream_url=stream_url,
                source_url=str(item.get("permalink") or f"https://audius.co/{track_id}"),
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


def create_online_providers() -> dict[str, object]:
    # SoundCloud remains visible but its API is disabled by default: its terms
    # prohibit multi-source on-demand aggregation without separate written approval.
    return {
        "Internet Archive": InternetArchiveProvider(),
        "Jamendo": JamendoProvider(),
        "SoundCloud": SoundCloudProvider(),
        "Audius": AudiusProvider(),
    }
