"""YouTube URL parsing and official YouTube DIAL/Lounge casting adapter."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import aiohttp

DIAL_PORT = 7678
LOUNGE_BASE = "https://www.youtube.com/api/lounge"
_DIAL_ORIGIN = "package:com.google.android.youtube"
_SCREEN_ID_RE = re.compile(r"<screenId>([0-9A-Za-z._-]+)</screenId>")
_VIDEO_ID_RE = re.compile(r"^[0-9A-Za-z_-]{11}$")
_YOUTUBE_HOSTS = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtu.be",
        "www.youtu.be",
        "youtube-nocookie.com",
        "www.youtube-nocookie.com",
    }
)
_TIME_TOKEN_RE = re.compile(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$", re.IGNORECASE)
_SCREEN_POLLS = 12
_SCREEN_POLL_DELAY = 0.5


class YouTubeLoungeError(Exception):
    """Error launching or casting a video via DIAL / YouTube Lounge."""


@dataclass(frozen=True, slots=True)
class YouTubeLink:
    """Parsed YouTube video/playlist link."""

    video_id: str
    playlist_id: str = ""
    start_seconds: int = 0

    def to_tizentube_args(self) -> str:
        """Build the query-string `args` accepted by TizenTubeStandalone `appControl`."""
        params: dict[str, str] = {"v": self.video_id}
        if self.playlist_id:
            params["list"] = self.playlist_id
        if self.start_seconds > 0:
            params["t"] = str(self.start_seconds)
        return urlencode(params)


def parse_start_seconds(raw: str | None) -> int:
    """Parse YouTube timestamp formats like '90', '90s', '1m30s', '1h2m3s'."""
    if not raw:
        return 0
    val = raw.strip()
    if val.isdigit():
        return int(val)
    match = _TIME_TOKEN_RE.match(val)
    if not match or not any(match.groups()):
        return 0
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2) or 0)
    seconds = int(match.group(3) or 0)
    return hours * 3600 + minutes * 60 + seconds


def parse_youtube_url(url: str) -> YouTubeLink | None:
    """Extract a YouTube video ID (plus optional playlist/start time), or None."""
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https"):
        return None
    host = (parsed.hostname or "").lower()
    if host not in _YOUTUBE_HOSTS:
        return None

    query = parse_qs(parsed.query)
    path_parts = [part for part in parsed.path.split("/") if part]
    video_id = ""

    if host in ("youtu.be", "www.youtu.be"):
        if path_parts:
            video_id = path_parts[0]
    elif path_parts and path_parts[0] in ("shorts", "live", "embed", "v"):
        if len(path_parts) >= 2:
            video_id = path_parts[1]
    elif "v" in query and query["v"]:
        video_id = query["v"][0]

    if not _VIDEO_ID_RE.match(video_id):
        return None

    playlist_id = query.get("list", [""])[0].strip()
    raw_time = query.get("t", query.get("start", [""]))[0]
    start_seconds = parse_start_seconds(raw_time)
    return YouTubeLink(
        video_id=video_id,
        playlist_id=playlist_id,
        start_seconds=start_seconds,
    )


def _iter_lounge_chunks(text: str) -> list[list[Any]]:
    chunks: list[list[Any]] = []
    pos = 0
    length = len(text)
    while pos < length:
        while pos < length and text[pos] in "\r\n ":
            pos += 1
        nl = text.find("\n", pos)
        if nl == -1:
            break
        size_line = text[pos:nl].strip()
        if not size_line.isdigit():
            pos = nl + 1
            continue
        size = int(size_line)
        body = text[nl + 1 : nl + 1 + size]
        pos = nl + 1 + size
        try:
            parsed = json.loads(body)
        except ValueError:
            continue
        if isinstance(parsed, list):
            chunks.append(parsed)
    return chunks


def parse_lounge_bind(text: str) -> tuple[str | None, str | None, int]:
    """Extract (SID, gsessionid, last_event_id) from a YouTube Lounge bind response."""
    sid: str | None = None
    gsession: str | None = None
    last_id = 0
    for events in _iter_lounge_chunks(text):
        for event in events:
            if not (isinstance(event, list) and len(event) == 2):
                continue
            ev_id, payload = event
            if isinstance(ev_id, int):
                last_id = max(last_id, ev_id)
            if not isinstance(payload, list) or len(payload) < 2:
                continue
            if payload[0] == "c" and isinstance(payload[1], str):
                sid = payload[1]
            elif payload[0] == "S" and isinstance(payload[1], str):
                gsession = payload[1]
    return sid, gsession, last_id


async def _discover_dial_youtube_urls(
    host: str,
    session: aiohttp.ClientSession,
    ct: aiohttp.ClientTimeout,
) -> list[str]:
    """Resolve the TV's DIAL Application-URL from :7678/nservice/ plus standard fallbacks."""
    urls: list[str] = []
    try:
        async with session.get(f"http://{host}:{DIAL_PORT}/nservice/", timeout=ct) as resp:
            app_url = (resp.headers.get("Application-URL") or "").strip().rstrip("/")
            if app_url:
                urls.append(f"{app_url}/YouTube")
    except (aiohttp.ClientError, TimeoutError, OSError):
        pass

    for fallback in (
        f"http://{host}:8080/ws/app/YouTube",
        f"http://{host}:8080/ws/apps/YouTube",
        f"http://{host}:8001/ws/apps/YouTube",
        f"http://{host}:{DIAL_PORT}/ws/apps/YouTube",
    ):
        if fallback not in urls:
            urls.append(fallback)
    return urls


async def async_play_youtube_official(
    host: str,
    session: aiohttp.ClientSession,
    link: YouTubeLink,
    *,
    client_name: str = "Home Assistant",
    timeout: float = 10.0,
) -> None:
    """Open the official YouTube app via DIAL and play `link` via YouTube Lounge."""
    ct = aiohttp.ClientTimeout(total=timeout)
    candidate_urls = await _discover_dial_youtube_urls(host, session, ct)

    try:
        dial_url: str | None = None
        last_status: int | None = None
        for candidate in candidate_urls:
            try:
                async with session.post(
                    candidate,
                    data="",
                    headers={
                        "Origin": _DIAL_ORIGIN,
                        "Content-Type": "application/x-www-form-urlencoded",
                    },
                    timeout=ct,
                ) as resp:
                    last_status = resp.status
                    if resp.status in (200, 201):
                        dial_url = candidate
                        break
            except (aiohttp.ClientError, TimeoutError, OSError):
                continue

        if dial_url is None:
            raise YouTubeLoungeError(f"TV refused YouTube DIAL launch (HTTP {last_status})")

        screen_id: str | None = None
        for _ in range(_SCREEN_POLLS):
            async with session.get(dial_url, timeout=ct) as resp:
                text = await resp.text()
            match = _SCREEN_ID_RE.search(text)
            if match:
                screen_id = match.group(1)
                break
            await asyncio.sleep(_SCREEN_POLL_DELAY)
        if not screen_id:
            raise YouTubeLoungeError("TV YouTube app did not report a DIAL screenId")

        async with session.post(
            f"{LOUNGE_BASE}/pairing/get_lounge_token_batch",
            data={"screen_ids": screen_id},
            timeout=ct,
        ) as resp:
            if resp.status != 200:
                raise YouTubeLoungeError(
                    f"YouTube lounge token request failed (HTTP {resp.status})"
                )
            token_data = await resp.json(content_type=None)
        try:
            lounge_token = str(token_data["screens"][0]["loungeToken"])
        except (KeyError, IndexError, TypeError) as exc:
            raise YouTubeLoungeError("YouTube returned no loungeToken") from exc

        async with session.post(
            f"{LOUNGE_BASE}/bc/bind",
            params={"RID": "1", "VER": "8", "CVER": "1", "auth_failure_option": "send_error"},
            data={
                "app": "web",
                "mdx-version": "3",
                "id": screen_id,
                "device": "REMOTE_CONTROL",
                "ui": "false",
                "theme": "cl",
                "loungeIdToken": lounge_token,
                "capabilities": "que,dsdtr,atp,vsp",
                "magnaKey": "cloudPairedDevice",
                "name": client_name,
            },
            timeout=ct,
        ) as resp:
            if resp.status != 200:
                raise YouTubeLoungeError(f"YouTube lounge bind failed (HTTP {resp.status})")
            bind_text = await resp.text()

        sid, gsession, aid = parse_lounge_bind(bind_text)
        if not sid or not gsession:
            raise YouTubeLoungeError("YouTube lounge bind did not return SID/gsessionid")

        async with session.post(
            f"{LOUNGE_BASE}/bc/bind",
            params={
                "name": client_name,
                "loungeIdToken": lounge_token,
                "SID": sid,
                "gsessionid": gsession,
                "AID": str(aid),
                "device": "REMOTE_CONTROL",
                "app": "web",
                "VER": "8",
                "v": "2",
                "RID": "2",
            },
            data={
                "count": "1",
                "ofs": "0",
                "req0__sc": "setPlaylist",
                "req0_videoId": link.video_id,
                "req0_currentTime": str(link.start_seconds),
                "req0_listId": link.playlist_id,
            },
            timeout=ct,
        ) as resp:
            if resp.status != 200:
                raise YouTubeLoungeError(f"YouTube setPlaylist failed (HTTP {resp.status})")
    except YouTubeLoungeError:
        raise
    except (aiohttp.ClientError, TimeoutError, OSError) as exc:
        raise YouTubeLoungeError(f"Failed to cast YouTube video to {host}") from exc
