"""Optional Samsung `com.samsung.tv.mobilebff` adapter over wss://:8002.

Provides custom HDMI / TV input names (`get.extsources` / `launch.extsource`) and
read-only Quick Settings telemetry (`get.settings.data` — Game Mode, TV Sleep Timer,
Energy Saving Solution, etc.) on supported 2022–2026 Tizen 6.5–9.0 TVs.

Zero external dependencies: pure `aiohttp` WebSockets. Never includes the pairing
token or WebSocket URL in raised error messages or logs.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import re
import ssl
import time
import uuid
from collections.abc import Callable
from typing import Any

import aiohttp

from ..const import DEFAULT_WS_PORT
from ..models import MobileBFFSetting, MobileBFFSource

MOBILEBFF_CHANNEL = "com.samsung.tv.mobilebff"
MOBILEBFF_EVENT = "/sec/tv/appdata/mobilebff"

_SETTING_PREFIX = "s/setting.layer."
_SOURCE_PREFIX = "s/source.layer."
_CMD_GET_SOURCES = "get.extsources"
_CMD_LAUNCH_SOURCE = "launch.extsource"
_CMD_GET_SETTINGS = "get.settings.data"
_EVENT_SETTING_UPDATE = "event.setting.update"
_STATUS_OK = "100"

# Never expose Wi-Fi SSID, paired Bluetooth names, or menu-only deep links.
_PRIVATE_TILES = frozenset({"network", "bt_devices", "more", "support", "multiview"})
_ON_OFF_ICON_RE = re.compile(r"_(on|off)(?:\.[a-z]+)?$", re.IGNORECASE)

_READY_GRACE_SECONDS = 1.5
_DEFAULT_QUIET_SECONDS = 1.5
_DEFAULT_COLLECT_LIMIT_SECONDS = 8.0

_LOGGER = logging.getLogger(__name__)


class MobileBFFError(Exception):
    """Base error communicating with Samsung's com.samsung.tv.mobilebff channel."""


class MobileBFFUnsupportedError(MobileBFFError):
    """TV does not host or answer the com.samsung.tv.mobilebff channel (e.g. Tizen 5.0)."""


class MobileBFFAuthError(MobileBFFError):
    """TV rejected the com.samsung.tv.mobilebff channel due to revoked pairing."""


def _extract_token(element: dict[str, Any]) -> str | None:
    """Return the untranslated option token (after `@`, or `_on`/`_off` icon suffix)."""
    item_id = element.get("id")
    if isinstance(item_id, str) and "@" in item_id:
        token = item_id.rsplit("@", 1)[1].strip()
        if token:
            return token
    icon = element.get("icon")
    if isinstance(icon, str):
        match = _ON_OFF_ICON_RE.search(icon)
        if match:
            return match.group(1).lower()
    return None


def _extract_port_key(source_id: str) -> str | None:
    """Extract canonical port key (e.g. `HDMI1`, `TV`) from `s/source.layer.hdmi@HDMI1`."""
    if "@" not in source_id:
        return None
    raw = source_id.rsplit("@", 1)[1].strip().upper().replace(" ", "")
    return raw or None


def parse_tile(tile: object) -> MobileBFFSetting | None:
    """Parse one Quick Settings tile dict into a `MobileBFFSetting`."""
    if not isinstance(tile, dict):
        return None
    tile_id = tile.get("id")
    if not isinstance(tile_id, str) or not tile_id.startswith(_SETTING_PREFIX):
        return None
    key = tile_id.removeprefix(_SETTING_PREFIX)
    if not key or key in _PRIVATE_TILES:
        return None
    elements = tile.get("elements")
    if not isinstance(elements, list) or not elements:
        return None
    if not all(isinstance(item, dict) for item in elements):
        return None
    try:
        idx = int(tile.get("current_element_index", 0))
    except (TypeError, ValueError):
        return None
    if not (0 <= idx < len(elements)):
        return None
    current = elements[idx]
    raw_label = current.get("subTitle")
    label = raw_label if isinstance(raw_label, str) and raw_label else None
    dimmed = current.get("dim") == "true"
    choices = tuple(tok for item in elements if (tok := _extract_token(item)) is not None)
    return MobileBFFSetting(
        key=key,
        value=_extract_token(current),
        label=label,
        choices=choices,
        dimmed=dimmed,
        placeholder=len(elements) == 1 and dimmed,
    )


def parse_tiles(tiles: object) -> dict[str, MobileBFFSetting]:
    """Parse a list of Quick Settings tiles, dropping private or malformed entries."""
    parsed: dict[str, MobileBFFSetting] = {}
    if not isinstance(tiles, list):
        return parsed
    for tile in tiles:
        setting = parse_tile(tile)
        if setting is not None:
            parsed[setting.key] = setting
    return parsed


def merge_settings(into: dict[str, MobileBFFSetting], new: dict[str, MobileBFFSetting]) -> None:
    """Merge `new` settings into `into`; a dimmed placeholder never hides a real value."""
    for key, setting in new.items():
        old = into.get(key)
        if setting.placeholder and old is not None and not old.placeholder:
            continue
        into[key] = setting


def parse_sources(response: object) -> list[MobileBFFSource]:
    """Parse `get.extsources` reply into a list of `MobileBFFSource` entries."""
    sources: list[MobileBFFSource] = []
    if not isinstance(response, list):
        return sources
    for item in response:
        if not isinstance(item, dict):
            continue
        source_id = item.get("sourceId")
        title = item.get("title")
        if (
            isinstance(source_id, str)
            and source_id.startswith(_SOURCE_PREFIX)
            and isinstance(title, str)
            and title.strip()
        ):
            sources.append(
                MobileBFFSource(
                    source_id=source_id,
                    name=title.strip(),
                    current=item.get("currentSource") == "true",
                    powered=item.get("powerState") == "1",
                    port_key=_extract_port_key(source_id),
                )
            )
    return sources


class SamsungMobileBFFClient:
    """Async client for wss://<host>:8002/api/v2/channels/com.samsung.tv.mobilebff."""

    def __init__(
        self,
        host: str,
        *,
        port: int = DEFAULT_WS_PORT,
        token: str | None = None,
        name: str = "HomeAssistantLocal",
        session: aiohttp.ClientSession | None = None,
        on_token: Callable[[str], None] | None = None,
    ) -> None:
        self._host = host
        self._port = port
        self._token = token
        self._name = name
        self._external_session = session
        self._on_token = on_token

    @property
    def token(self) -> str | None:
        return self._token

    def set_token(self, token: str | None) -> None:
        self._token = token

    def _build_url(self) -> str:
        encoded_name = base64.b64encode(self._name.encode("utf-8")).decode("ascii")
        url = (
            f"wss://{self._host}:{self._port}"
            f"/api/v2/channels/{MOBILEBFF_CHANNEL}?name={encoded_name}"
        )
        if self._token:
            url += f"&token={self._token}"
        return url

    @staticmethod
    def _ssl_context() -> ssl.SSLContext:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        with contextlib.suppress(ssl.SSLError):
            ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
        return ctx

    async def _receive_frame(self, ws: aiohttp.ClientWebSocketResponse) -> dict[str, Any]:
        incoming = await ws.receive()
        if incoming.type in (
            aiohttp.WSMsgType.CLOSE,
            aiohttp.WSMsgType.CLOSING,
            aiohttp.WSMsgType.CLOSED,
            aiohttp.WSMsgType.ERROR,
        ):
            raise MobileBFFError(f"MobileBFF channel closed on {self._host}:{self._port}") from None
        if incoming.type is not aiohttp.WSMsgType.TEXT:
            return {}
        try:
            frame = json.loads(incoming.data)
        except ValueError:
            return {}
        if not isinstance(frame, dict):
            return {}
        if frame.get("event") == "ms.channel.unauthorized":
            raise MobileBFFAuthError(
                f"MobileBFF channel unauthorized on {self._host}:{self._port}"
            ) from None
        return frame

    def _handle_connect_token(self, frame: dict[str, Any]) -> None:
        data = frame.get("data")
        token = data.get("token") if isinstance(data, dict) else None
        if isinstance(token, str) and token:
            self._token = token
            if self._on_token is not None:
                self._on_token(token)

    @staticmethod
    def _decode_payload(frame: dict[str, Any]) -> dict[str, Any] | None:
        if frame.get("event") != MOBILEBFF_EVENT:
            return None
        raw = frame.get("data")
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except ValueError:
                return None
        return raw if isinstance(raw, dict) else None

    async def _wait_ready(
        self,
        ws: aiohttp.ClientWebSocketResponse,
        *,
        timeout: float,
        ready_grace: float = _READY_GRACE_SECONDS,
    ) -> None:
        """Wait for `ms.channel.connect`, then `ms.channel.ready` (grace fallback for 2022 TVs)."""
        connected = False
        try:
            async with asyncio.timeout(timeout):
                while True:
                    wait_s = ready_grace if connected else timeout
                    try:
                        frame = await asyncio.wait_for(self._receive_frame(ws), wait_s)
                    except TimeoutError:
                        if connected:
                            return
                        raise
                    event = frame.get("event")
                    if event == "ms.channel.connect":
                        connected = True
                        self._handle_connect_token(frame)
                    elif event == "ms.channel.ready" and connected:
                        return
        except TimeoutError:
            raise MobileBFFUnsupportedError(
                f"MobileBFF channel did not become ready on {self._host}:{self._port}"
            ) from None

    async def _send_command(
        self,
        ws: aiohttp.ClientWebSocketResponse,
        command_id: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float,
    ) -> object:
        seq_id = f"stl.{uuid.uuid4().hex[:12]}"
        await ws.send_json(
            {
                "method": "ms.channel.emit",
                "params": {
                    "event": MOBILEBFF_EVENT,
                    "to": "host",
                    "data": json.dumps(
                        {
                            "version": "0.2",
                            "id": command_id,
                            "seqId": seq_id,
                            "lastUpdated": "",
                            "params": params or {},
                            "timeout": int(timeout * 1000),
                        }
                    ),
                },
            }
        )
        try:
            async with asyncio.timeout(timeout):
                while True:
                    payload = self._decode_payload(await self._receive_frame(ws))
                    if payload is None or payload.get("seqId") != seq_id:
                        continue
                    code = str(payload.get("statusCode") or "")
                    if code != _STATUS_OK:
                        raise MobileBFFError(
                            f"TV {self._host} refused mobilebff {command_id} (status {code})"
                        ) from None
                    return payload.get("response")
        except TimeoutError:
            raise MobileBFFUnsupportedError(
                f"No response to mobilebff {command_id} on {self._host}:{self._port}"
            ) from None

    async def _collect_setting_updates(
        self,
        ws: aiohttp.ClientWebSocketResponse,
        *,
        quiet_seconds: float,
        limit_seconds: float,
    ) -> dict[str, MobileBFFSetting]:
        updates: dict[str, MobileBFFSetting] = {}
        if quiet_seconds <= 0 or limit_seconds <= 0:
            return updates
        now = time.monotonic()
        hard_limit = now + limit_seconds
        quiet_until = now + quiet_seconds
        while (remaining := min(hard_limit, quiet_until) - time.monotonic()) > 0:
            try:
                async with asyncio.timeout(remaining):
                    frame = await self._receive_frame(ws)
            except (TimeoutError, MobileBFFError):
                break
            payload = self._decode_payload(frame)
            if payload is None or payload.get("id") != _EVENT_SETTING_UPDATE:
                continue
            quiet_until = time.monotonic() + quiet_seconds
            response = payload.get("response")
            if isinstance(response, dict):
                merge_settings(updates, parse_tiles(response.get("updateElement")))
        return updates

    async def _open_ws(
        self, session: aiohttp.ClientSession, *, timeout: float
    ) -> aiohttp.ClientWebSocketResponse:
        try:
            async with asyncio.timeout(timeout):
                return await session.ws_connect(
                    self._build_url(),
                    ssl=self._ssl_context(),
                    heartbeat=None,
                )
        except (aiohttp.ClientError, OSError, TimeoutError):
            raise MobileBFFError(
                f"Could not connect to mobilebff channel on {self._host}:{self._port}"
            ) from None

    async def async_read_sources(self, *, timeout: float = 5.0) -> list[MobileBFFSource]:
        """Read external inputs (custom HDMI names, active/powered state) via `get.extsources`."""
        own_session = self._external_session is None
        session = self._external_session or aiohttp.ClientSession()
        try:
            ws = await self._open_ws(session, timeout=timeout)
            try:
                await self._wait_ready(ws, timeout=timeout)
                resp = await self._send_command(ws, _CMD_GET_SOURCES, timeout=timeout)
                return parse_sources(resp)
            finally:
                with contextlib.suppress(aiohttp.ClientError, OSError):
                    await ws.close()
        finally:
            if own_session:
                await session.close()

    async def async_launch_source(self, source_id: str, *, timeout: float = 5.0) -> None:
        """Switch TV input via `launch.extsource` (`s/source.layer.hdmi@HDMI1`)."""
        own_session = self._external_session is None
        session = self._external_session or aiohttp.ClientSession()
        try:
            ws = await self._open_ws(session, timeout=timeout)
            try:
                await self._wait_ready(ws, timeout=timeout)
                await self._send_command(
                    ws, _CMD_LAUNCH_SOURCE, {"requestId": source_id}, timeout=timeout
                )
            finally:
                with contextlib.suppress(aiohttp.ClientError, OSError):
                    await ws.close()
        finally:
            if own_session:
                await session.close()

    async def async_read_settings(
        self,
        *,
        timeout: float = 6.0,
        collect_quiet: float = _DEFAULT_QUIET_SECONDS,
        collect_limit: float = _DEFAULT_COLLECT_LIMIT_SECONDS,
    ) -> dict[str, MobileBFFSetting]:
        """Read Quick Settings tiles via `get.settings.data` + trailing updates."""
        own_session = self._external_session is None
        session = self._external_session or aiohttp.ClientSession()
        try:
            ws = await self._open_ws(session, timeout=timeout)
            try:
                await self._wait_ready(ws, timeout=timeout)
                resp = await self._send_command(ws, _CMD_GET_SETTINGS, timeout=timeout)
                settings = parse_tiles(resp)
                merge_settings(
                    settings,
                    await self._collect_setting_updates(
                        ws, quiet_seconds=collect_quiet, limit_seconds=collect_limit
                    ),
                )
                return settings
            finally:
                with contextlib.suppress(aiohttp.ClientError, OSError):
                    await ws.close()
        finally:
            if own_session:
                await session.close()

    async def async_probe_and_read(
        self,
        *,
        timeout: float = 4.0,
        ready_grace: float = _READY_GRACE_SECONDS,
        collect_quiet: float = _DEFAULT_QUIET_SECONDS,
        collect_limit: float = _DEFAULT_COLLECT_LIMIT_SECONDS,
    ) -> tuple[list[MobileBFFSource], dict[str, MobileBFFSetting]]:
        """Read custom sources and Quick Settings over a single WebSocket connection."""
        own_session = self._external_session is None
        session = self._external_session or aiohttp.ClientSession()
        try:
            ws = await self._open_ws(session, timeout=timeout)
            try:
                await self._wait_ready(ws, timeout=timeout, ready_grace=ready_grace)
                sources_resp = await self._send_command(ws, _CMD_GET_SOURCES, timeout=timeout)
                sources = parse_sources(sources_resp)
                settings: dict[str, MobileBFFSetting] = {}
                try:
                    settings_resp = await self._send_command(ws, _CMD_GET_SETTINGS, timeout=timeout)
                    settings = parse_tiles(settings_resp)
                    merge_settings(
                        settings,
                        await self._collect_setting_updates(
                            ws, quiet_seconds=collect_quiet, limit_seconds=collect_limit
                        ),
                    )
                except MobileBFFError as exc:
                    _LOGGER.debug("MobileBFF settings read skipped on %s: %s", self._host, exc)
                return sources, settings
            finally:
                with contextlib.suppress(aiohttp.ClientError, OSError):
                    await ws.close()
        finally:
            if own_session:
                await session.close()
