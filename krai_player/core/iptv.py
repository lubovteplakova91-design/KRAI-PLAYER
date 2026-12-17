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
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen
import json
import re
import xml.etree.ElementTree as ET


MAX_PLAYLIST_BYTES = 5 * 1024 * 1024
MAX_XMLTV_BYTES = 15 * 1024 * 1024
MAX_CHANNELS = 10000
MAX_PROGRAMMES = 100000
_ALLOWED_SCHEMES = {"http", "https"}
_ATTR_RE = re.compile(r'([A-Za-z0-9_-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')')


class IPTVError(ValueError):
    """Invalid or unsupported IPTV input."""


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


def _safe_http_url(value: str, *, base_url: str = "") -> str:
    url = urljoin(base_url, str(value or "").strip()) if base_url else str(value or "").strip()
    parsed = urlparse(url)
    if parsed.scheme.lower() not in _ALLOWED_SCHEMES or not parsed.netloc:
        raise IPTVError("Поддерживаются только HTTP/HTTPS URL каналов и плейлистов.")
    if parsed.username or parsed.password:
        raise IPTVError("URL с логином или паролем не принимаются; используйте безопасную авторизацию источника.")
    return url


def _parse_extinf(line: str) -> tuple[dict, str]:
    body = line[len("#EXTINF:"):].strip()
    comma = body.find(",")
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
            url = _safe_http_url(line, base_url=source)
        except IPTVError:
            pending = None
            continue
        key = url.casefold()
        if key in seen:
            pending = None
            continue
        seen.add(key)
        attrs = pending["attrs"]
        title = pending["title"] or attrs.get("tvg-name") or urlparse(url).netloc
        channels.append(IPTVChannel(
            name=title[:300],
            url=url,
            tvg_id=str(attrs.get("tvg-id") or "")[:200],
            logo=(urljoin(source, attrs.get("tvg-logo", "")) if attrs.get("tvg-logo") else ""),
            group=str(attrs.get("group-title") or "Без категории")[:120],
            country=str(attrs.get("tvg-country") or "")[:80],
            language=str(attrs.get("tvg-language") or "")[:80],
            source=source,
        ))
        pending = None
        if len(channels) >= MAX_CHANNELS:
            break
    return channels


def fetch_text(url: str, *, max_bytes: int, timeout: float = 12.0) -> str:
    """Download a bounded UTF-8 text document without trusting Content-Length."""
    safe_url = _safe_http_url(url)
    request = Request(safe_url, headers={"User-Agent": "KRAI-PLAYER/1.0", "Accept": "application/x-mpegURL, application/xml, text/plain, */*"})
    try:
        with urlopen(request, timeout=timeout) as response:
            final_url = _safe_http_url(response.geturl())
            payload = response.read(max_bytes + 1)
    except Exception as exc:
        raise IPTVError(f"Не удалось загрузить источник: {exc}") from exc
    if len(payload) > max_bytes:
        raise IPTVError(f"Источник превышает лимит {max_bytes // (1024 * 1024)} МБ.")
    try:
        return payload.decode("utf-8-sig")
    except UnicodeDecodeError:
        return payload.decode("utf-8", errors="replace")


def load_m3u_url(url: str, timeout: float = 12.0) -> list[IPTVChannel]:
    safe_url = _safe_http_url(url)
    return parse_m3u(fetch_text(safe_url, max_bytes=MAX_PLAYLIST_BYTES, timeout=timeout), source=safe_url)


def load_m3u_file(path: str | Path) -> list[IPTVChannel]:
    file_path = Path(path)
    try:
        payload = file_path.read_bytes()
    except OSError as exc:
        raise IPTVError(f"Не удалось прочитать файл плейлиста: {exc}") from exc
    if len(payload) > MAX_PLAYLIST_BYTES:
        raise IPTVError("Плейлист превышает допустимый размер 5 МБ.")
    try:
        content = payload.decode("utf-8-sig")
    except UnicodeDecodeError:
        content = payload.decode("cp1251", errors="replace")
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


def load_xmltv_url(url: str, timeout: float = 12.0) -> tuple[dict[str, dict], list[EPGProgramme]]:
    return parse_xmltv(fetch_text(url, max_bytes=MAX_XMLTV_BYTES, timeout=timeout))


def current_programme(programmes: Iterable[EPGProgramme], channel_id: str, now: datetime | None = None) -> EPGProgramme | None:
    instant = now or datetime.now(timezone.utc)
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    for item in programmes:
        if item.channel_id == channel_id and item.start <= instant and (item.stop is None or instant < item.stop):
            return item
    return None


class IPTVLibrary:
    """Persist user channels, favorites and bounded recent-play history in settings."""
    def __init__(self, database, history_limit: int = 200):
        self.db = database
        self.history_limit = max(1, int(history_limit))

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
