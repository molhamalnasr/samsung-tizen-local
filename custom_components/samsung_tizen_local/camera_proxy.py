"""Short-lived token-authenticated local camera snapshot & MJPEG proxy for the On-TV Agent."""

from __future__ import annotations

import asyncio
import contextlib
import secrets
import time
from dataclasses import dataclass

from aiohttp import web
from homeassistant.components import camera, media_source
from homeassistant.components.http import HomeAssistantView
from homeassistant.components.media_player import async_process_play_media_url
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .const import DOMAIN

PROXY_SNAPSHOT_PATH = f"/api/{DOMAIN}/camera_snapshot/{{token}}"
PROXY_STREAM_PATH = f"/api/{DOMAIN}/camera_stream/{{token}}"
_STORE_KEY = f"{DOMAIN}_camera_proxy_store"
_VIEWS_KEY = f"{DOMAIN}_camera_proxy_views_registered"
_MAX_TOKEN_TTL_SECONDS = 660.0
_MIN_TOKEN_TTL_SECONDS = 120.0


@dataclass
class _ProxyToken:
    entity_id: str
    entry_id: str
    expires_at: float
    refresh_interval: float = 1.0


class CameraProxyStore:
    """In-memory store for short-lived, single-camera TV display tokens."""

    def __init__(self) -> None:
        self._tokens: dict[str, _ProxyToken] = {}

    def _prune(self) -> None:
        now = time.monotonic()
        expired = [tok for tok, meta in self._tokens.items() if meta.expires_at <= now]
        for tok in expired:
            self._tokens.pop(tok, None)

    def issue(
        self,
        *,
        entity_id: str,
        entry_id: str,
        ttl_seconds: float = 120.0,
        refresh_interval: float = 1.0,
    ) -> str:
        """Issue a cryptographically random short-lived token scoped to one camera entity."""
        self._prune()
        clamped_ttl = max(_MIN_TOKEN_TTL_SECONDS, min(_MAX_TOKEN_TTL_SECONDS, float(ttl_seconds)))
        token = secrets.token_urlsafe(24)
        self._tokens[token] = _ProxyToken(
            entity_id=entity_id,
            entry_id=entry_id,
            expires_at=time.monotonic() + clamped_ttl,
            refresh_interval=max(0.25, min(10.0, float(refresh_interval))),
        )
        return token

    def lookup(self, token: str) -> _ProxyToken | None:
        """Return valid token metadata or None if missing/expired."""
        self._prune()
        meta = self._tokens.get(token)
        if meta is None or meta.expires_at <= time.monotonic():
            self._tokens.pop(token, None)
            return None
        return meta

    def revoke_entry(self, entry_id: str) -> int:
        """Revoke all proxy tokens belonging to `entry_id`."""
        to_remove = [tok for tok, meta in self._tokens.items() if meta.entry_id == entry_id]
        for tok in to_remove:
            self._tokens.pop(tok, None)
        return len(to_remove)


def get_camera_proxy_store(hass: HomeAssistant) -> CameraProxyStore:
    """Return the singleton CameraProxyStore for this Home Assistant instance."""
    store: CameraProxyStore | None = hass.data.get(_STORE_KEY)
    if store is None:
        store = CameraProxyStore()
        hass.data[_STORE_KEY] = store
    return store


def resolve_local_base_url(hass: HomeAssistant) -> str:
    """Return a LAN-reachable Home Assistant base URL for the TV to fetch media/cameras."""
    for kwargs in (
        {"allow_external": False, "prefer_external": False},
        {"allow_internal": True, "allow_external": True, "prefer_external": False},
    ):
        with contextlib.suppress(NoURLAvailableError, TypeError):
            url = get_url(hass, **kwargs)
            if url:
                return str(url).rstrip("/")
    return ""


async def async_resolve_tv_media_url(hass: HomeAssistant, raw_url: str) -> str:
    """Resolve `media-source://`, `/local/...`, or `http(s)://` into a TV-reachable URL."""
    url = raw_url.strip()
    if not url:
        return ""
    if media_source.is_media_source_id(url):
        resolved = await media_source.async_resolve_media(hass, url, None)
        url = resolved.url
    if url.startswith("/"):
        processed = async_process_play_media_url(hass, url)
        if processed.startswith("http://") or processed.startswith("https://"):
            return processed
        base = resolve_local_base_url(hass)
        return f"{base}{url}" if base else processed
    return url


class _CameraSnapshotView(HomeAssistantView):
    """Serve a single JPEG snapshot for a short-lived display token."""

    url = PROXY_SNAPSHOT_PATH
    name = f"api:{DOMAIN}:camera_snapshot"
    requires_auth = False

    def __init__(self, store: CameraProxyStore) -> None:
        self._store = store

    async def get(self, request: web.Request, token: str) -> web.StreamResponse:
        meta = self._store.lookup(token)
        if meta is None:
            return web.Response(status=404, text="Token expired or invalid")
        hass: HomeAssistant = request.app["hass"]
        try:
            image = await camera.async_get_image(hass, meta.entity_id, timeout=10)
        except HomeAssistantError:
            return web.Response(status=502, text="Camera snapshot unavailable")
        return web.Response(
            body=image.content,
            content_type=image.content_type or "image/jpeg",
            headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
        )


class _CameraStreamView(HomeAssistantView):
    """Serve a live MJPEG stream (with automatic snapshot-loop fallback) for a display token."""

    url = PROXY_STREAM_PATH
    name = f"api:{DOMAIN}:camera_stream"
    requires_auth = False

    def __init__(self, store: CameraProxyStore) -> None:
        self._store = store

    async def get(self, request: web.Request, token: str) -> web.StreamResponse:
        meta = self._store.lookup(token)
        if meta is None:
            return web.Response(status=404, text="Token expired or invalid")
        hass: HomeAssistant = request.app["hass"]
        with contextlib.suppress(HomeAssistantError, AttributeError):
            mjpeg = await camera.async_get_mjpeg_stream(hass, request, meta.entity_id)
            if mjpeg is not None:
                return mjpeg

        # Fallback: serve multipart/x-mixed-replace JPEG loop so any camera entity streams smoothly
        boundary = "samsungtizenframe"
        resp = web.StreamResponse(
            status=200,
            reason="OK",
            headers={
                "Content-Type": f"multipart/x-mixed-replace; boundary={boundary}",
                "Cache-Control": "no-store, no-cache, must-revalidate",
            },
        )
        await resp.prepare(request)
        try:
            while self._store.lookup(token) is not None:
                try:
                    image = await camera.async_get_image(hass, meta.entity_id, timeout=10)
                except HomeAssistantError:
                    await asyncio.sleep(meta.refresh_interval)
                    continue
                ctype = image.content_type or "image/jpeg"
                part = (
                    (
                        f"--{boundary}\r\n"
                        f"Content-Type: {ctype}\r\n"
                        f"Content-Length: {len(image.content)}\r\n\r\n"
                    ).encode()
                    + image.content
                    + b"\r\n"
                )
                await resp.write(part)
                await asyncio.sleep(meta.refresh_interval)
        except (asyncio.CancelledError, ConnectionResetError, OSError):
            pass
        return resp


def async_setup_camera_proxy(hass: HomeAssistant) -> CameraProxyStore:
    """Register the token-authenticated local camera proxy views once per HA instance."""
    store = get_camera_proxy_store(hass)
    if hass.data.get(_VIEWS_KEY):
        return store
    hass.data[_VIEWS_KEY] = True
    hass.http.register_view(_CameraSnapshotView(store))
    hass.http.register_view(_CameraStreamView(store))
    return store
