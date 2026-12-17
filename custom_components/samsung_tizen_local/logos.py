"""App logo lookup and on-demand public favicon downloader for Samsung Tizen Local.

User-provided or downloaded logos live in `/config/samsung_tizen_local/apps/`
and are served by Home Assistant at `/samsung_tizen_local_logos/` (keeping
`/config/www/` clean so tools like Spook never flag unreferenced public files).
No copyrighted third-party logos are bundled in this repository.
"""

from __future__ import annotations

import contextlib
import re
from pathlib import Path

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.util import slugify

from .const import DEFAULT_AGENT_APP_ID

LOGO_FOLDER = ("samsung_tizen_local", "apps")
LOGO_URL_BASE = "/samsung_tizen_local_logos"
LOGO_URL_PREFIX = f"{LOGO_URL_BASE}/"
_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".svg")
_PNG_SIGNATURE = bytes.fromhex("89504e470d0a1a0a")
_PNG_HEADER_LEN = 24
_MIN_PNG_WIDTH = 32
_BRAND_ICON = Path(__file__).parent / "brand" / "icon@2x.png"

LOGO_SITES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("tizentube", "youtube", "youtubekids", "youtubetv"), "youtube.com"),
    (("netflix",), "netflix.com"),
    (("disney",), "disneyplus.com"),
    (("prime video", "amazon prime"), "primevideo.com"),
    (("rakuten",), "rakuten.tv"),
    (("apple tv",), "tv.apple.com"),
    (("apple music",), "music.apple.com"),
    (("spotify",), "spotify.com"),
    (("deezer",), "deezer.com"),
    (("anghami", "أنغامي"), "anghami.com"),
    (("shahid", "شاهد"), "shahid.mbc.net"),
    (("osn",), "osnplus.com"),
    (("starzplay", "starz play"), "starzplay.com"),
    (("tod", "bein"), "tod.tv"),
    (("watch it", "watchit"), "watchit.com"),
    (("plex",), "plex.tv"),
    (("jellyfin",), "jellyfin.org"),
    (("emby",), "emby.media"),
    (("kodi",), "kodi.tv"),
    (("stremio",), "stremio.com"),
    (("twitch",), "twitch.tv"),
    (("tiktok",), "tiktok.com"),
    (("max", "hbo"), "max.com"),
    (("paramount",), "paramountplus.com"),
    (("pluto",), "pluto.tv"),
    (("tubi",), "tubitv.com"),
    (("googleplaymovie", "google play"), "play.google.com"),
    (("iboplayer", "ibo player"), "iboplayer.com"),
    (("geforce",), "nvidia.com"),
    (("xbox",), "xbox.com"),
    (("steam",), "steampowered.com"),
    (("apps2samsung",), "github.com"),
    (
        ("smartthings", "internet", "browser", "gallery", "samsung", "universal guide", "livetv"),
        "samsung.com",
    ),
)

_ICON_URLS = (
    "https://www.google.com/s2/favicons?domain={domain}&sz=256",
    "https://{domain}/apple-touch-icon.png",
)


def _scan_logo_folder(folder: Path) -> dict[str, str]:
    """Return mapping of lower-cased filename stem -> filename."""
    if not folder.is_dir():
        return {}
    return {
        path.stem.casefold(): path.name
        for path in sorted(folder.iterdir())
        if path.is_file() and path.suffix.lower() in _EXTENSIONS
    }


def match_logos(files: dict[str, str], apps: dict[str, str]) -> dict[str, str]:
    """Resolve app_id -> `/local/samsung_tizen_local/apps/<file>` for available logos."""
    matched: dict[str, str] = {}
    for app_id, name in apps.items():
        for candidate in (app_id, name, slugify(name)):
            if candidate and (filename := files.get(candidate.casefold())):
                matched[app_id] = LOGO_URL_PREFIX + filename
                break
    return matched


def logo_domain_for_name(name: str) -> str | None:
    """Return the public website domain whose icon represents `name`, if known."""
    folded = name.casefold()
    for keywords, domain in LOGO_SITES:
        for keyword in keywords:
            escaped = re.escape(keyword)
            pattern = rf"\b{escaped}\b" if keyword.isascii() else escaped
            if re.search(pattern, folded):
                return domain
    return None


def png_width(data: bytes) -> int:
    """Return PNG pixel width from IHDR, or 0 if not a valid PNG."""
    if len(data) < _PNG_HEADER_LEN or data[:8] != _PNG_SIGNATURE:
        return 0
    return int.from_bytes(data[16:20], "big")


async def _fetch_best_png(session: aiohttp.ClientSession, domain: str) -> bytes:
    best = b""
    best_w = 0
    timeout = aiohttp.ClientTimeout(total=8.0)
    for template in _ICON_URLS:
        url = template.format(domain=domain)
        with contextlib.suppress(aiohttp.ClientError, TimeoutError, OSError):
            async with session.get(url, timeout=timeout) as resp:
                if resp.status != 200:
                    continue
                body = await resp.read()
                width = png_width(body)
                if width > best_w:
                    best = body
                    best_w = width
    return best


def logo_folder_path(hass: HomeAssistant) -> Path:
    """Return the on-disk directory where app logos are stored."""
    return Path(hass.config.path(*LOGO_FOLDER))


def ensure_logo_folder(folder: Path) -> None:
    """Ensure the app logo directory exists before static path registration."""
    folder.mkdir(parents=True, exist_ok=True)


def _write_logo(folder: Path, filename: str, data: bytes) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / filename).write_bytes(data)


async def async_get_app_logos(hass: HomeAssistant, apps: dict[str, str]) -> dict[str, str]:
    """Scan `/config/samsung_tizen_local/apps/` and return app_id -> logo URL."""
    folder = logo_folder_path(hass)
    files = await hass.async_add_executor_job(_scan_logo_folder, folder)
    return match_logos(files, apps)


async def async_download_app_logos(
    hass: HomeAssistant,
    apps: dict[str, str],
    session: aiohttp.ClientSession,
) -> dict[str, str]:
    """Download missing app logos into `/config/samsung_tizen_local/apps/`."""
    folder = logo_folder_path(hass)
    existing_files = await hass.async_add_executor_job(_scan_logo_folder, folder)
    already_matched = match_logos(existing_files, apps)
    results: dict[str, str] = {}
    domain_cache: dict[str, bytes] = {}

    for app_id, name in apps.items():
        if app_id in already_matched:
            results[app_id] = "kept"
            continue

        data = b""
        if app_id == DEFAULT_AGENT_APP_ID and _BRAND_ICON.is_file():
            data = await hass.async_add_executor_job(_BRAND_ICON.read_bytes)
        elif domain := logo_domain_for_name(name):
            if domain not in domain_cache:
                domain_cache[domain] = await _fetch_best_png(session, domain)
            data = domain_cache[domain]
        else:
            results[app_id] = "unknown"
            continue

        if png_width(data) < _MIN_PNG_WIDTH:
            results[app_id] = "not_found"
            continue

        stem = slugify(name) or slugify(app_id) or "app"
        filename = f"{stem}.png"
        await hass.async_add_executor_job(_write_logo, folder, filename, data)
        results[app_id] = "downloaded"

    return results
