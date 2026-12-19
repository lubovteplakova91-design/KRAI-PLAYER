"""IPTV playlist and XMLTV primitives for KRAI PLAYER.

The module deliberately handles catalogue metadata only. Stream availability is
not inferred from an HTTP status or an M3U entry; playback must be confirmed by
the shared LibVLC engine.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Iterable
from urllib.parse import parse_qsl, urljoin, urlparse, urlsplit, urlunsplit
from urllib.request import Request, urlopen
import json
import csv
import hashlib
import gzip
import io
import re
import socket
import time
import unicodedata
import xml.etree.ElementTree as ET


MAX_PLAYLIST_BYTES = 5 * 1024 * 1024
MAX_XMLTV_BYTES = 15 * 1024 * 1024
MAX_CHANNELS = 10000
MAX_PROGRAMMES = 100000
_ALLOWED_SCHEMES = {"http", "https"}
# Network protocols supported by the bundled LibVLC input modules. Local file
# URLs, SMB shares and arbitrary URI schemes are intentionally excluded.
ALLOWED_STREAM_SCHEMES = frozenset({
    "http", "https", "rtsp", "rtsps", "rtmp", "rtmps",
    "rtp", "udp", "mms", "mmsh", "mmsu", "srt",
})
_ATTR_RE = re.compile(r'([A-Za-z0-9_-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')')


class IPTVError(ValueError):
    """Invalid or unsupported IPTV input."""


class IPTVCancelled(IPTVError):
    """A network/file import was cancelled before it could be committed."""


@dataclass(frozen=True)
class IPTVChannel:
    name: str
    url: str
    tvg_id: str = ""
    logo: str = ""
    group: str = "Без категории"
    country: str = ""
    language: str = ""
    source: str = ""
    availability_status: str = "Не проверен"
    # Keep the source tvg-name distinct from the user-facing EXTINF title.
    tvg_name: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class EPGProgramme:
    channel_id: str
    title: str
    start: datetime
    stop: datetime | None = None
    description: str = ""
    category: str = ""

    def as_dict(self) -> dict:
        return {
            "channel_id": self.channel_id,
            "title": self.title,
            "start": self.start.isoformat(),
            "stop": self.stop.isoformat() if self.stop else "",
            "description": self.description,
            "category": self.category,
        }


def _is_tokenized_or_xtream_url(value: str) -> bool:
    parsed = urlparse(str(value or ""))
    host = parsed.netloc.casefold()
    path = parsed.path.casefold()
    if "xtream" in host or path.endswith("/get.php") or "player_api.php" in path:
        return True
    segments = [part for part in path.strip("/").split("/") if part]
    if len(segments) >= 4 and segments[0] in ("live", "movie", "series"):
        return True
    restricted_query_keys = {
        "token", "access_token", "auth", "auth_key", "signature", "sig",
        "jwt", "session", "expires", "exp", "hdnea", "st", "hash", "md5",
        "api_key", "apikey", "username", "password", "user", "pass",
    }
    query_keys = {key.casefold() for key, _value in parse_qsl(parsed.query, keep_blank_values=True)}
    return bool(query_keys.intersection(restricted_query_keys))


def _safe_http_url(value: str, *, base_url: str = "") -> str:
    url = urljoin(base_url, str(value or "").strip()) if base_url else str(value or "").strip()
    parsed = urlparse(url)
    if parsed.scheme.lower() not in _ALLOWED_SCHEMES or not parsed.netloc:
        raise IPTVError("Поддерживаются только HTTP/HTTPS URL каналов и плейлистов.")
    if parsed.username or parsed.password:
        raise IPTVError("URL с логином или паролем не принимаются; используйте безопасную авторизацию источника.")
    return url


def _safe_stream_url(value: str, *, base_url: str = "") -> str:
    """Validate a remote VLC stream URL without allowing local-file or credential URLs."""
    url = urljoin(base_url, str(value or "").strip()) if base_url else str(value or "").strip()
    parsed = urlsplit(url)
    scheme = parsed.scheme.casefold()
    if scheme not in ALLOWED_STREAM_SCHEMES or not parsed.netloc or not parsed.hostname:
        raise IPTVError(
            "Плейлист содержит неподдерживаемый URL потока. "
            "Разрешены HTTP(S), RTSP(S), RTMP(S), RTP, UDP, MMS и SRT."
        )
    if parsed.username or parsed.password:
        raise IPTVError("URL потока со встроенным логином или паролем не принимается.")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise IPTVError("В URL потока указан некорректный порт.") from exc
    return url


def stream_url_identity(value: str) -> str:
    """Normalize case-insensitive URL parts but preserve case-sensitive paths/queries."""
    raw = str(value or "").strip()
    parsed = urlsplit(raw)
    scheme = parsed.scheme.casefold()
    host = parsed.hostname
    if scheme not in ALLOWED_STREAM_SCHEMES or not host:
        return raw.casefold()
    try:
        port = parsed.port
    except ValueError:
        return raw.casefold()
    normalized_host = host.casefold()
    if ":" in normalized_host and not normalized_host.startswith("["):
        normalized_host = f"[{normalized_host}]"
    default_ports = {
        "http": 80, "https": 443, "rtsp": 554, "rtsps": 322,
        "rtmp": 1935, "rtmps": 443,
    }
    default_port = default_ports.get(scheme)
    if port is not None and default_port is not None and port != default_port:
        normalized_host += f":{port}"
    elif port is not None and default_port is None:
        normalized_host += f":{port}"
    return urlunsplit((scheme, normalized_host, parsed.path, parsed.query, ""))


def _parse_extinf(line: str) -> tuple[dict, str]:
    body = line[len("#EXTINF:"):].strip()
    # A comma inside a quoted attribute is not the title separator.
    quote = ""
    comma = -1
    for index, char in enumerate(body):
        if quote:
            if char == quote:
                quote = ""
        elif char in ('"', "'"):
            quote = char
        elif char == ",":
            comma = index
            break
    if comma < 0:
        attrs_text, title = body, ""
    else:
        attrs_text, title = body[:comma], body[comma + 1:].strip()
    attrs = {}
    for match in _ATTR_RE.finditer(attrs_text):
        attrs[match.group(1).lower()] = match.group(2) if match.group(2) is not None else match.group(3)
    if not title:
        title = attrs.get("tvg-name", "")
    return attrs, title.strip()


def parse_m3u(text: str, source: str = "") -> list[IPTVChannel]:
    """Parse M3U/M3U8 text, preserving useful tvg metadata and resolving URLs."""
    if not isinstance(text, str) or not text.strip():
        raise IPTVError("Плейлист пуст.")
    if len(text.encode("utf-8")) > MAX_PLAYLIST_BYTES:
        raise IPTVError("Плейлист превышает допустимый размер 5 МБ.")
    lines = text.lstrip("\ufeff").splitlines()
    if not lines or not lines[0].strip().upper().startswith("#EXTM3U"):
        raise IPTVError("Файл не является M3U/M3U8: отсутствует заголовок #EXTM3U.")
    channels: list[IPTVChannel] = []
    pending: dict | None = None
    seen: set[str] = set()
    for raw in lines[1:]:
        line = raw.strip()
        if not line:
            continue
        if line.upper().startswith("#EXTINF:"):
            attrs, title = _parse_extinf(line)
            pending = {"attrs": attrs, "title": title}
            continue
        if line.startswith("#"):
            continue
        if pending is None:
            continue
        try:
            url = _safe_stream_url(line, base_url=source)
            # Signed/query-token and operator-supplied Xtream-style URLs are valid
            # playlist entries. The user owns the playlist and the UI separately
            # requires an explicit rights attestation before starting a channel.
            # URL userinfo (user:password@host) remains rejected by _safe_http_url.
        except IPTVError:
            pending = None
            continue
        # URL paths and query values can be case-sensitive.
        key = url
        if key in seen:
            pending = None
            continue
        seen.add(key)
        attrs = pending["attrs"]
        title = pending["title"] or attrs.get("tvg-name") or urlparse(url).netloc
        if "[geo-blocked]" in title.casefold():
            pending = None
            continue
        source_path = urlparse(source).path.casefold()
        inferred_country = "RU" if "/countries/ru.m3u" in source_path else ""
        inferred_language = "rus" if "/languages/rus.m3u" in source_path else ""
        category_slug = source_path.rsplit("/categories/", 1)[-1].split(".", 1)[0] if "/categories/" in source_path else ""
        category_labels = {
            "news": "Новости", "movies": "Кино", "sports": "Спорт",
            "music": "Музыка", "entertainment": "Развлекательные",
            "kids": "Детские", "documentary": "Документальные",
            "education": "Познавательные", "general": "Общие",
        }
        inferred_group = category_labels.get(category_slug, "Без категории")
        channels.append(IPTVChannel(
            name=title[:300],
            url=url,
            tvg_id=str(attrs.get("tvg-id") or "")[:200],
            logo=(urljoin(source, attrs.get("tvg-logo", "")) if attrs.get("tvg-logo") else ""),
            group=str(attrs.get("group-title") or inferred_group)[:120],
            country=str(attrs.get("tvg-country") or inferred_country)[:80],
            language=str(attrs.get("tvg-language") or inferred_language)[:80],
            source=source,
            availability_status="Не проверен",
            tvg_name=str(attrs.get("tvg-name") or "")[:300],
        ))
        pending = None
        if len(channels) >= MAX_CHANNELS:
            break
    return channels


def fetch_text(
    url: str, *, max_bytes: int, timeout: float = 12.0,
    fallback_encoding: str | None = None,
    cancel_event=None,
    response_callback=None,
    total_timeout: float | None = None,
    read_timeout: float = 2.0,
) -> str:
    """Download a bounded UTF-8 document with cancellation and a hard total deadline.

    Reads are performed in small chunks with an inactivity timeout and a total
    deadline, so a peer that trickles a few bytes forever cannot keep an import
    alive indefinitely. response_callback lets the owning QThread close an
    active response when the user cancels or the application shuts down.
    """
    safe_url = _safe_http_url(url)
    request = Request(safe_url, headers={
        "User-Agent": "KRAI-PLAYER/1.0",
        "Accept": "application/x-mpegURL, application/xml, text/plain, */*",
        "Accept-Encoding": "gzip",
    })
    if cancel_event is not None and cancel_event.is_set():
        raise IPTVCancelled("Загрузка источника отменена.")

    operation_timeout = (
        max(float(timeout), min(30.0, float(timeout) * 2.0))
        if total_timeout is None else max(0.1, float(total_timeout))
    )
    deadline = time.monotonic() + operation_timeout
    response = None
    payload_buffer = bytearray()
    compressed = False
    try:
        response = urlopen(request, timeout=max(0.1, float(timeout)))
        if response_callback is not None:
            response_callback(response)
        _safe_http_url(response.geturl())
        compressed = (
            response.headers.get("Content-Encoding", "").casefold() == "gzip"
            or urlparse(safe_url).path.casefold().endswith(".gz")
        )
        try:
            expected_length = int(response.headers.get("Content-Length") or -1)
        except (TypeError, ValueError):
            expected_length = -1

        raw = getattr(getattr(response, "fp", None), "raw", None)
        sock = getattr(raw, "_sock", None)
        idle_timeout = max(0.1, min(float(read_timeout), float(timeout)))
        read_chunk = getattr(response, "read1", None)
        if not callable(read_chunk):
            read_chunk = response.read

        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise IPTVCancelled("Загрузка источника отменена.")
            # http.client closes response.fp as soon as Content-Length bytes have
            # been consumed. On Windows the underlying socket then becomes an
            # invalid SOCKET handle; never settimeout() on it again.
            try:
                if callable(getattr(response, "isclosed", None)) and response.isclosed():
                    break
            except Exception:
                pass
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise IPTVError(
                    f"Истекло общее время ожидания источника ({operation_timeout:.1f} с)."
                )
            if sock is not None:
                try:
                    if callable(getattr(sock, "fileno", None)) and sock.fileno() < 0:
                        if callable(getattr(response, "isclosed", None)) and response.isclosed():
                            break
                        raise OSError("HTTP response socket is closed before the response body ended.")
                    sock.settimeout(max(0.1, min(idle_timeout, remaining)))
                except OSError as exc:
                    if callable(getattr(response, "isclosed", None)) and response.isclosed():
                        break
                    if cancel_event is not None and cancel_event.is_set():
                        raise IPTVCancelled("Загрузка источника отменена.") from exc
                    raise IPTVError(f"Соединение с источником закрыто: {exc}") from exc
            try:
                chunk = read_chunk(min(65536, max_bytes + 1 - len(payload_buffer)))
            except (TimeoutError, socket.timeout) as exc:
                if cancel_event is not None and cancel_event.is_set():
                    raise IPTVCancelled("Загрузка источника отменена.") from exc
                if time.monotonic() >= deadline:
                    raise IPTVError(
                        f"Истекло общее время ожидания источника ({operation_timeout:.1f} с)."
                    ) from exc
                raise IPTVError(
                    f"Источник не передавал данные более {idle_timeout:.1f} с."
                ) from exc
            if not chunk:
                break
            payload_buffer.extend(chunk)
            if len(payload_buffer) > max_bytes:
                raise IPTVError(
                    f"Источник превышает лимит {max_bytes // (1024 * 1024)} МБ."
                )
        if expected_length >= 0 and len(payload_buffer) != expected_length:
            raise IPTVError(
                "Источник передал неполные данные: "
                f"получено {len(payload_buffer)} из {expected_length} байт."
            )
    except IPTVCancelled:
        raise
    except IPTVError:
        raise
    except Exception as exc:
        if cancel_event is not None and cancel_event.is_set():
            raise IPTVCancelled("Загрузка источника отменена.") from exc
        raise IPTVError(f"Не удалось загрузить источник: {exc}") from exc
    finally:
        if response_callback is not None:
            try:
                response_callback(None)
            except Exception:
                pass
        if response is not None:
            try:
                response.close()
            except Exception:
                pass

    if cancel_event is not None and cancel_event.is_set():
        raise IPTVCancelled("Загрузка источника отменена.")
    payload = bytes(payload_buffer)
    if compressed:
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(payload)) as archive:
                payload = archive.read(max_bytes + 1)
        except (OSError, EOFError) as exc:
            raise IPTVError(f"Не удалось распаковать gzip-источник: {exc}") from exc
        if len(payload) > max_bytes:
            raise IPTVError(
                f"Распакованный источник превышает лимит {max_bytes // (1024 * 1024)} МБ."
            )
    if cancel_event is not None and cancel_event.is_set():
        raise IPTVCancelled("Загрузка источника отменена.")
    try:
        return payload.decode("utf-8-sig")
    except UnicodeDecodeError:
        if fallback_encoding:
            try:
                return payload.decode(fallback_encoding)
            except (LookupError, UnicodeDecodeError):
                pass
        return payload.decode("utf-8", errors="replace")


def load_m3u_url(
    url: str, timeout: float = 12.0, *,
    cancel_event=None, response_callback=None,
) -> list[IPTVChannel]:
    safe_url = _safe_http_url(url)
    content = fetch_text(
        safe_url, max_bytes=MAX_PLAYLIST_BYTES, timeout=timeout,
        fallback_encoding="cp1251", cancel_event=cancel_event,
        response_callback=response_callback,
    )
    if cancel_event is not None and cancel_event.is_set():
        raise IPTVCancelled("Загрузка плейлиста отменена.")
    return parse_m3u(content, source=safe_url)


def load_m3u_file(path: str | Path, *, cancel_event=None) -> list[IPTVChannel]:
    if cancel_event is not None and cancel_event.is_set():
        raise IPTVCancelled("Загрузка плейлиста отменена.")
    file_path = Path(path)
    try:
        with file_path.open("rb") as handle:
            payload = handle.read(MAX_PLAYLIST_BYTES + 1)
    except OSError as exc:
        raise IPTVError(f"Не удалось прочитать файл плейлиста: {exc}") from exc
    if len(payload) > MAX_PLAYLIST_BYTES:
        raise IPTVError("Плейлист превышает допустимый размер 5 МБ.")
    try:
        content = payload.decode("utf-8-sig")
    except UnicodeDecodeError:
        content = payload.decode("cp1251", errors="replace")
    if cancel_event is not None and cancel_event.is_set():
        raise IPTVCancelled("Загрузка плейлиста отменена.")
    return parse_m3u(content, source=file_path.resolve().as_uri())


def _xmltv_time(value: str) -> datetime:
    raw = str(value or "").strip()
    match = re.fullmatch(r"(\d{14})(?:\s*([+-]\d{4}))?", raw)
    if not match:
        raise IPTVError(f"Некорректное время XMLTV: {raw[:40]}")
    dt = datetime.strptime(match.group(1), "%Y%m%d%H%M%S")
    offset = match.group(2)
    if offset:
        sign = 1 if offset[0] == "+" else -1
        minutes = sign * (int(offset[1:3]) * 60 + int(offset[3:5]))
        from datetime import timedelta
        return dt.replace(tzinfo=timezone(timedelta(minutes=minutes))).astimezone(timezone.utc)
    return dt.replace(tzinfo=timezone.utc)


def parse_xmltv(text: str) -> tuple[dict[str, dict], list[EPGProgramme]]:
    """Parse XMLTV channel names and programme schedule into UTC-aware records."""
    if not isinstance(text, str) or not text.strip():
        raise IPTVError("EPG пуст.")
    if len(text.encode("utf-8")) > MAX_XMLTV_BYTES:
        raise IPTVError("EPG превышает допустимый размер 15 МБ.")
    if re.search(r"<!\s*(DOCTYPE|ENTITY)\b", text, flags=re.IGNORECASE):
        raise IPTVError("XMLTV с DTD/ENTITY запрещён из соображений безопасности.")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise IPTVError(f"Некорректный XMLTV: {exc}") from exc
    if root.tag != "tv":
        raise IPTVError("XMLTV должен содержать корневой элемент <tv>.")
    channels: dict[str, dict] = {}
    for node in root.findall("channel")[:MAX_CHANNELS]:
        channel_id = str(node.get("id") or "").strip()
        if not channel_id:
            continue
        names = [x.text.strip() for x in node.findall("display-name") if x.text and x.text.strip()]
        icon = node.find("icon")
        channels[channel_id] = {"id": channel_id, "name": names[0] if names else channel_id,
                                "names": names, "icon": str(icon.get("src") or "") if icon is not None else ""}
    programmes: list[EPGProgramme] = []
    for node in root.findall("programme")[:MAX_PROGRAMMES]:
        channel_id = str(node.get("channel") or "").strip()
        title_node = node.find("title")
        title = (title_node.text or "").strip() if title_node is not None else ""
        if not channel_id or not title:
            continue
        try:
            start = _xmltv_time(node.get("start", ""))
            stop = _xmltv_time(node.get("stop", "")) if node.get("stop") else None
        except IPTVError:
            continue
        if stop and stop <= start:
            continue
        desc_node = node.find("desc")
        cat_node = node.find("category")
        programmes.append(EPGProgramme(
            channel_id=channel_id, title=title[:500], start=start, stop=stop,
            description=(desc_node.text or "").strip()[:4000] if desc_node is not None else "",
            category=(cat_node.text or "").strip()[:120] if cat_node is not None else "",
        ))
    programmes.sort(key=lambda item: (item.channel_id, item.start))
    return channels, programmes


def load_xmltv_file(path: str, *, cancel_event=None) -> tuple[dict[str, dict], list[EPGProgramme]]:
    if cancel_event is not None and cancel_event.is_set():
        raise IPTVCancelled("Загрузка XMLTV отменена.")
    file_path = Path(path).expanduser()
    if not file_path.is_file():
        raise IPTVError("XMLTV-файл не найден.")
    max_bytes = 15 * 1024 * 1024
    try:
        with file_path.open("rb") as handle:
            payload = handle.read(max_bytes + 1)
        if len(payload) > max_bytes:
            raise IPTVError("XMLTV-файл превышает лимит 15 МБ.")
        if file_path.suffix.casefold() == ".gz":
            with gzip.GzipFile(fileobj=io.BytesIO(payload)) as archive:
                payload = archive.read(max_bytes + 1)
            if len(payload) > max_bytes:
                raise IPTVError("Распакованный XMLTV превышает лимит 15 МБ.")
        content = payload.decode("utf-8-sig", errors="replace")
    except OSError as exc:
        raise IPTVError(f"Не удалось прочитать XMLTV-файл: {exc}") from exc
    if cancel_event is not None and cancel_event.is_set():
        raise IPTVCancelled("Загрузка XMLTV отменена.")
    return parse_xmltv(content)


def load_xmltv_url(
    url: str, timeout: float = 12.0, *,
    cancel_event=None, response_callback=None,
) -> tuple[dict[str, dict], list[EPGProgramme]]:
    content = fetch_text(
        url, max_bytes=MAX_XMLTV_BYTES, timeout=timeout,
        cancel_event=cancel_event, response_callback=response_callback,
    )
    return parse_xmltv(content)


def _normalize_epg_channel_name(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", str(value or "")).casefold().strip()
    return re.sub(r"[^\w]+", "", normalized, flags=re.UNICODE)


def match_xmltv_channel_id(channel: IPTVChannel | dict, epg_channels: dict[str, dict]) -> str:
    """Match by exact tvg-id first, then by a unique exact display-name identity."""
    if not isinstance(epg_channels, dict) or not epg_channels:
        return ""
    if isinstance(channel, IPTVChannel):
        values = channel.as_dict()
    else:
        values = dict(channel or {})
    raw_id = str(values.get("tvg_id") or "").strip()
    candidates = []
    for alias in re.split(r"[|;]", raw_id):
        alias = alias.strip()
        if not alias:
            continue
        candidates.append(alias)
        if "@" in alias:
            candidates.append(alias.split("@", 1)[0])
    for candidate in candidates:
        if candidate in epg_channels:
            return candidate

    # Prefer the source tvg-name alias, then the displayed EXTINF title.
    # Only a unique exact normalized match is safe; ambiguous names are not guessed.
    lookup_names = {
        normalized for normalized in (
            _normalize_epg_channel_name(values.get("tvg_name") or ""),
            _normalize_epg_channel_name(values.get("name") or ""),
        ) if normalized
    }
    if not lookup_names:
        return ""
    matches = set()
    for channel_id, record in epg_channels.items():
        names = record.get("names") or [record.get("name") or ""]
        if any(_normalize_epg_channel_name(value) in lookup_names for value in names):
            matches.add(str(channel_id))
    return next(iter(matches)) if len(matches) == 1 else ""


def current_programme(programmes: Iterable[EPGProgramme], channel_id: str, now: datetime | None = None) -> EPGProgramme | None:
    instant = now or datetime.now(timezone.utc)
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    for item in programmes:
        if item.channel_id == channel_id and item.start <= instant and (item.stop is None or instant < item.stop):
            return item
    return None


RUSSIAN_CATALOG_URL = "https://iptv-org.github.io/iptv/countries/ru.m3u"
RUSSIAN_FEDERAL_CHANNEL_IDS = frozenset({
    "ChannelOne.ru", "Russia1.ru", "Russia24.ru", "RussiaK.ru",
    "NTV.ru", "Match.ru", "Mir.ru", "Mir24.ru", "OTR.ru",
    "RENTV.ru", "RTRPlaneta.ru", "Spas.ru", "STS.ru", "TNT.ru",
    "Zvezda.ru",
})
RUSSIAN_LANGUAGE_CATALOG_URL = "https://iptv-org.github.io/iptv/languages/rus.m3u"
IPTV_ORG_CHANNEL_DATABASE_URL = "https://raw.githubusercontent.com/iptv-org/database/master/data/channels.csv"


def parse_channel_metadata(csv_text: str, country: str = "RU") -> dict[str, dict]:
    """Read public channel metadata; it describes channels, not streaming rights."""
    if len(str(csv_text).encode("utf-8")) > 15 * 1024 * 1024:
        raise IPTVError("База метаданных каналов превышает 15 МБ.")
    result = {}
    reader = csv.DictReader(str(csv_text or "").splitlines())
    for row in reader:
        if str(row.get("country") or "").upper() != str(country).upper():
            continue
        if str(row.get("is_nsfw") or "").casefold() == "true":
            continue
        channel_id = str(row.get("id") or "").strip()
        if not channel_id:
            continue
        categories = [x.strip().casefold() for x in str(row.get("categories") or "").split(";") if x.strip()]
        result[channel_id] = {
            "name": str(row.get("name") or ""),
            "country": str(row.get("country") or ""),
            "categories": categories,
            "website": str(row.get("website") or ""),
            "owners": str(row.get("owners") or ""),
        }
    return result


def enrich_channel_metadata(channels: Iterable[IPTVChannel | dict], metadata: dict[str, dict]) -> list[dict]:
    labels = {
        "news": "Новости",
        "movies": "Фильмы и сериалы",
        "series": "Фильмы и сериалы",
        "sports": "Спортивные",
        "music": "Музыкальные",
        "entertainment": "Развлекательные",
        "family": "Развлекательные",
        "kids": "Детские",
        "documentary": "Познавательные",
        "education": "Познавательные",
        "science": "Познавательные",
        "culture": "Познавательные",
        "travel": "Познавательные",
        "general": "Общие",
        "animation": "Детские",
        "lifestyle": "Познавательные",
        "auto": "Познавательные",
        "legislative": "Общественно-политические",
        "business": "Общественно-политические",
        "religious": "Религиозные",
        "weather": "Познавательные",
        "outdoor": "Познавательные",
    }
    output = []
    for value in channels:
        item = value.as_dict() if isinstance(value, IPTVChannel) else dict(value)
        channel_id = str(item.get("tvg_id") or "").split("@", 1)[0].strip()
        record = metadata.get(channel_id, {})
        raw_categories = list(record.get("categories") or [])
        categories = []
        for raw_category in raw_categories:
            label = labels.get(
                str(raw_category).casefold(),
                str(raw_category).replace("_", " ").replace("-", " ").title(),
            )
            if label and label not in categories:
                categories.append(label)

        # Attach the federal category only to real IDs already present in the
        # imported M3U. This creates no channels and invents no stream URLs.
        country_value = str(item.get("country") or record.get("country") or "").upper()
        if channel_id in RUSSIAN_FEDERAL_CHANNEL_IDS:
            if "Россия — федеральные" not in categories:
                categories.insert(0, "Россия — федеральные")
            country_value = country_value or "RU"
        elif country_value and country_value not in {"RU", "RUS", "RUSSIA", "РОССИЯ"}:
            if "Другие страны" not in categories:
                categories.insert(0, "Другие страны")

        if categories and item.get("group") in ("", "Без категории"):
            fallback_group = next(
                (category for category in categories
                 if category not in {"Россия — федеральные", "Другие страны"}),
                categories[0],
            )
            item["group"] = fallback_group
        item["categories"] = categories
        if record.get("website"):
            item["official_website"] = record["website"]
        if record.get("owners"):
            item["channel_owners"] = record["owners"]
        item["country"] = country_value or item.get("country") or record.get("country", "")
        item["availability_status"] = item.get("availability_status") or "Не проверен"
        item["rights_confirmed_by_user"] = bool(item.get("rights_confirmed_by_user", False))
        item["rights_status"] = (
            "Пользователь подтвердил права"
            if item["rights_confirmed_by_user"] else "Права не подтверждены"
        )
        output.append(item)
    return output

def load_russian_catalog(
    timeout: float = 15.0, *, cancel_event=None, response_callback=None,
) -> list[dict]:
    """Load the public RU catalogue and enrich imported entries with metadata.

    The public repository is a discovery catalogue, not a grant of retransmission
    rights. Metadata is best-effort: a temporary CSV failure must not discard an
    M3U that was downloaded successfully.
    """
    channels = load_m3u_url(
        RUSSIAN_CATALOG_URL, timeout=timeout,
        cancel_event=cancel_event, response_callback=response_callback,
    )
    if cancel_event is not None and cancel_event.is_set():
        raise IPTVCancelled("Загрузка каталога отменена.")
    try:
        metadata_text = fetch_text(
            IPTV_ORG_CHANNEL_DATABASE_URL,
            max_bytes=15 * 1024 * 1024,
            timeout=timeout,
            cancel_event=cancel_event,
            response_callback=response_callback,
        )
        metadata = parse_channel_metadata(metadata_text, country="RU")
    except IPTVCancelled:
        raise
    except IPTVError:
        metadata = {}
    return enrich_channel_metadata(channels, metadata)


class IPTVLibrary:
    """Persist user channels, favorites and bounded recent-play history in settings."""
    def __init__(self, database, history_limit: int = 200):
        self.db = database
        self.history_limit = max(1, int(history_limit))

    def sources(self) -> list[dict]:
        try:
            value = json.loads(self.db.get_setting("iptv_sources", "[]"))
            return value if isinstance(value, list) else []
        except (TypeError, ValueError):
            return []

    def add_source(self, name: str, url: str, kind: str = "m3u") -> dict:
        if kind == "local":
            local_path = Path(str(url)).expanduser().resolve()
            if not local_path.is_file():
                raise IPTVError("Локальный IPTV-плейлист не найден.")
            safe_url = str(local_path)
        else:
            safe_url = _safe_http_url(url)
        values = self.sources()
        source_key = (
            safe_url.casefold() if kind == "local"
            else stream_url_identity(safe_url)
        )
        if any(
            (
                str(item.get("url") or "").casefold()
                if item.get("kind") == "local"
                else stream_url_identity(str(item.get("url") or ""))
            ) == source_key
            for item in values
        ):
            raise IPTVError("Этот IPTV-источник уже добавлен.")
        source = {
            "id": hashlib.sha256(safe_url.encode("utf-8")).hexdigest()[:16],
            "name": str(name or safe_url)[:160],
            "url": safe_url,
            "kind": "local" if kind == "local" else ("xmltv" if kind == "xmltv" else "m3u"),
            "enabled": True,
            "priority": len(values),
        }
        values.append(source)
        self.db.set_setting("iptv_sources", json.dumps(values, ensure_ascii=False))
        return source

    def remove_source(self, source_id: str) -> bool:
        values = self.sources()
        source = next((item for item in values if str(item.get("id")) == str(source_id)), None)
        if source is None:
            return False
        values = [item for item in values if str(item.get("id")) != str(source_id)]
        self.db.set_setting("iptv_sources", json.dumps(values, ensure_ascii=False))
        channels = [item for item in self.channels() if str(item.get("source_id") or "") != str(source_id)]
        self.replace_channels(channels)
        remaining_urls = {str(item.get("url")) for item in channels}
        favorites = [url for url in self.favorites() if url in remaining_urls]
        self.db.set_setting("iptv_favorites", json.dumps(favorites, ensure_ascii=False))
        return True

    def replace_source_channels(self, source: dict, channels: Iterable[IPTVChannel | dict]) -> int:
        source_id = str(source.get("id") or "")
        saved_channels = self.channels()
        previous = [
            item for item in saved_channels
            if str(item.get("source_id") or "") == source_id
        ]
        previous_by_url = {
            stream_url_identity(str(item.get("url") or "")): item
            for item in previous if item.get("url")
        }
        incoming = []
        for value in channels:
            item = value.as_dict() if isinstance(value, IPTVChannel) else dict(value)
            item["source_id"] = source_id
            item["source"] = str(source.get("url") or item.get("source") or "")
            incoming.append(item)

        previous_urls = set(previous_by_url)
        incoming_urls = {
            stream_url_identity(str(item.get("url") or ""))
            for item in incoming if item.get("url")
        }
        playlist_changed = previous_urls != incoming_urls
        if playlist_changed:
            # A changed set of stream URLs requires the operator to re-attest
            # source rights. A routine refresh with the same URLs does not.
            self.update_source(source_id, rights_confirmed_by_user=False)

        preserved_fields = (
            "availability_status", "last_error", "video_frame_confirmed",
            "video_frame_size", "audio_loopback_status",
            "playback_duration_confirmed", "playing_duration_seconds",
        )
        for item in incoming:
            url_key = stream_url_identity(str(item.get("url") or ""))
            old = previous_by_url.get(url_key)
            if old is not None:
                for key in preserved_fields:
                    if key in old:
                        item[key] = old[key]
            if playlist_changed:
                item["rights_confirmed_by_user"] = False
                item["rights_status"] = "Права не подтверждены"
            else:
                item["rights_confirmed_by_user"] = bool(
                    old and old.get("rights_confirmed_by_user", False)
                )
                item["rights_status"] = (
                    str(old.get("rights_status") or "Права не подтверждены")
                    if old else "Права не подтверждены"
                )

        existing = [
            item for item in saved_channels
            if str(item.get("source_id") or "") != source_id
        ]
        self.replace_channels(existing + incoming)
        return len(incoming)

    def update_source(self, source_id: str, **changes) -> bool:
        allowed = {"name", "enabled", "priority", "rights_confirmed_by_user"}
        values = self.sources()
        found = False
        for item in values:
            if str(item.get("id")) == str(source_id):
                for key, value in changes.items():
                    if key in allowed:
                        item[key] = str(value)[:160] if key == "name" else value
                found = True
                break
        if found:
            self.db.set_setting("iptv_sources", json.dumps(values, ensure_ascii=False))
        return found

    def channels(self) -> list[dict]:
        try:
            value = json.loads(self.db.get_setting("iptv_channels", "[]"))
            return value if isinstance(value, list) else []
        except (TypeError, ValueError):
            return []

    def replace_channels(self, channels: Iterable[IPTVChannel | dict]) -> int:
        values = [item.as_dict() if isinstance(item, IPTVChannel) else dict(item) for item in channels]
        self.db.set_setting("iptv_channels", json.dumps(values, ensure_ascii=False))
        return len(values)

    def favorites(self) -> list[str]:
        try:
            value = json.loads(self.db.get_setting("iptv_favorites", "[]"))
            return [str(x) for x in value] if isinstance(value, list) else []
        except (TypeError, ValueError):
            return []

    def toggle_favorite(self, channel_url: str) -> bool:
        values = self.favorites()
        if channel_url in values:
            values.remove(channel_url)
            enabled = False
        else:
            values.append(channel_url)
            enabled = True
        self.db.set_setting("iptv_favorites", json.dumps(values, ensure_ascii=False))
        return enabled

    def history(self) -> list[dict]:
        try:
            value = json.loads(self.db.get_setting("iptv_history", "[]"))
            return value if isinstance(value, list) else []
        except (TypeError, ValueError):
            return []

    def record_play(self, channel: dict) -> None:
        values = [x for x in self.history() if x.get("url") != channel.get("url")]
        values.insert(0, {"name": str(channel.get("name") or ""),
                          "url": str(channel.get("url") or ""),
                          "tvg_id": str(channel.get("tvg_id") or "")})
        self.db.set_setting("iptv_history", json.dumps(values[:self.history_limit], ensure_ascii=False))
